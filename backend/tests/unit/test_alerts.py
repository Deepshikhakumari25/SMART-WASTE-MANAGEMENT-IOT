"""Unit tests for the alert lifecycle state machine against PostgreSQL."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta

import pytest
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError

from app.models import Alert
from app.schemas.telemetry import AlertPayload
from app.services.alerts import (
    apply_offline_alerts,
    apply_sensor_error_alerts,
    apply_valid_reading_alerts,
    create_alert_if_absent,
    reconcile_device_alert,
    reset_alerts_on_collection,
    resolve_active_alerts,
)
from app.utils.classification import AlertType, BinStatus, SensorStatus
from tests.helpers import create_bin

T0 = datetime(2026, 12, 17, 9, 0, tzinfo=UTC)


def active_alerts(session, bin_id: str = "BIN001") -> list[Alert]:
    session.expire_all()
    return list(
        session.scalars(
            select(Alert)
            .where(Alert.bin_id == bin_id, Alert.resolved_at.is_(None))
            .order_by(Alert.id)
        ).all()
    )


def all_alerts(session, bin_id: str = "BIN001") -> list[Alert]:
    session.expire_all()
    return list(
        session.scalars(select(Alert).where(Alert.bin_id == bin_id).order_by(Alert.id)).all()
    )


class TestThresholdTransitions:
    def test_entering_monitor_creates_one_alert_and_repeats_do_not_duplicate(self, db_session):
        bin_row = create_bin(db_session)
        created = apply_valid_reading_alerts(db_session, bin_row, BinStatus.MONITOR, 60.0, T0)
        db_session.commit()
        assert [alert.alert_type for alert in created] == ["MONITOR"]
        assert bin_row.last_threshold_status == "MONITOR"
        assert created[0].acknowledged is False
        assert "60.00%" in created[0].message

        for minute in range(1, 5):
            again = apply_valid_reading_alerts(
                db_session, bin_row, BinStatus.MONITOR, 62.0 + minute, T0 + timedelta(minutes=minute)
            )
            assert again == []
        db_session.commit()
        assert len(active_alerts(db_session)) == 1

    def test_band_escalation_resolves_previous_and_creates_new_alert(self, db_session):
        bin_row = create_bin(db_session)
        apply_valid_reading_alerts(db_session, bin_row, BinStatus.MONITOR, 55.0, T0)
        db_session.commit()
        apply_valid_reading_alerts(db_session, bin_row, BinStatus.ALMOST_FULL, 82.0, T0 + timedelta(minutes=5))
        db_session.commit()
        active = active_alerts(db_session)
        assert [alert.alert_type for alert in active] == ["ALMOST_FULL"]

        apply_valid_reading_alerts(db_session, bin_row, BinStatus.CRITICAL, 93.0, T0 + timedelta(minutes=10))
        db_session.commit()
        active = active_alerts(db_session)
        assert [alert.alert_type for alert in active] == ["CRITICAL"]

        alerts = all_alerts(db_session)
        assert [(alert.alert_type, alert.resolved_at is not None) for alert in alerts] == [
            ("MONITOR", True),
            ("ALMOST_FULL", True),
            ("CRITICAL", False),
        ]

    def test_entering_normal_resolves_all_threshold_alerts(self, db_session):
        bin_row = create_bin(db_session)
        apply_valid_reading_alerts(db_session, bin_row, BinStatus.CRITICAL, 95.0, T0)
        db_session.commit()
        created = apply_valid_reading_alerts(db_session, bin_row, BinStatus.NORMAL, 10.0, T0 + timedelta(minutes=30))
        db_session.commit()
        assert created == []
        assert active_alerts(db_session) == []
        assert bin_row.last_threshold_status == "NORMAL"
        resolved = all_alerts(db_session)[0].resolved_at
        assert resolved == T0 + timedelta(minutes=30)

    def test_normal_to_normal_creates_nothing(self, db_session):
        bin_row = create_bin(db_session)
        assert apply_valid_reading_alerts(db_session, bin_row, BinStatus.NORMAL, 5.0, T0) == []
        assert apply_valid_reading_alerts(db_session, bin_row, BinStatus.NORMAL, 10.0, T0 + timedelta(minutes=5)) == []
        db_session.commit()
        assert all_alerts(db_session) == []
        assert bin_row.last_threshold_status == "NORMAL"

    def test_downgrade_from_critical_to_monitor_resolves_and_creates_monitor(self, db_session):
        bin_row = create_bin(db_session)
        apply_valid_reading_alerts(db_session, bin_row, BinStatus.CRITICAL, 92.0, T0)
        db_session.commit()
        apply_valid_reading_alerts(db_session, bin_row, BinStatus.MONITOR, 65.0, T0 + timedelta(minutes=10))
        db_session.commit()
        alerts = all_alerts(db_session)
        assert [(alert.alert_type, alert.resolved_at is not None) for alert in alerts] == [
            ("CRITICAL", True),
            ("MONITOR", False),
        ]


class TestConnectivityTransitions:
    def test_sensor_error_is_separate_from_threshold_alert(self, db_session):
        bin_row = create_bin(db_session)
        apply_valid_reading_alerts(db_session, bin_row, BinStatus.CRITICAL, 95.0, T0)
        db_session.commit()

        error = apply_sensor_error_alerts(db_session, bin_row, SensorStatus.NO_ECHO.value, T0 + timedelta(minutes=1))
        db_session.commit()
        assert error is not None and error.alert_type == "SENSOR_ERROR"
        assert "NO_ECHO" in error.message
        assert {alert.alert_type for alert in active_alerts(db_session)} == {"CRITICAL", "SENSOR_ERROR"}

        # Repeated sensor errors do not duplicate.
        assert apply_sensor_error_alerts(db_session, bin_row, SensorStatus.NO_ECHO.value, T0 + timedelta(minutes=2)) is None
        db_session.commit()

        # Recovery resolves the sensor error but keeps the critical alert running
        # without creating a duplicate CRITICAL alert.
        created = apply_valid_reading_alerts(db_session, bin_row, BinStatus.CRITICAL, 96.0, T0 + timedelta(minutes=3))
        db_session.commit()
        assert created == []
        assert [alert.alert_type for alert in active_alerts(db_session)] == ["CRITICAL"]

    def test_offline_is_server_managed_and_keeps_threshold_alert(self, db_session):
        bin_row = create_bin(db_session)
        apply_valid_reading_alerts(db_session, bin_row, BinStatus.ALMOST_FULL, 85.0, T0)
        apply_sensor_error_alerts(db_session, bin_row, SensorStatus.TIMEOUT.value, T0 + timedelta(seconds=5))
        db_session.commit()

        offline = apply_offline_alerts(
            db_session, bin_row, now=T0 + timedelta(seconds=60), offline_after_seconds=30
        )
        db_session.commit()
        assert offline is not None and offline.alert_type == "OFFLINE"
        assert bin_row.current_status == "OFFLINE"
        assert bin_row.current_sensor_status == "NO_DATA"
        assert bin_row.last_threshold_status == "ALMOST_FULL"
        assert {alert.alert_type for alert in active_alerts(db_session)} == {"ALMOST_FULL", "OFFLINE"}

        # Running offline handling again is idempotent.
        assert (
            apply_offline_alerts(
                db_session, bin_row, now=T0 + timedelta(seconds=90), offline_after_seconds=30
            )
            is None
        )
        db_session.commit()
        assert len(active_alerts(db_session)) == 2

        # Reconnect in the same band resolves OFFLINE and does not duplicate ALMOST_FULL.
        created = apply_valid_reading_alerts(db_session, bin_row, BinStatus.ALMOST_FULL, 86.0, T0 + timedelta(minutes=2))
        db_session.commit()
        assert created == []
        assert [alert.alert_type for alert in active_alerts(db_session)] == ["ALMOST_FULL"]

    def test_reconnect_into_higher_band_creates_new_threshold_alert(self, db_session):
        bin_row = create_bin(db_session)
        apply_valid_reading_alerts(db_session, bin_row, BinStatus.MONITOR, 60.0, T0)
        apply_offline_alerts(db_session, bin_row, now=T0 + timedelta(seconds=60), offline_after_seconds=30)
        db_session.commit()
        created = apply_valid_reading_alerts(db_session, bin_row, BinStatus.CRITICAL, 92.0, T0 + timedelta(minutes=2))
        db_session.commit()
        assert [alert.alert_type for alert in created] == ["CRITICAL"]
        assert [alert.alert_type for alert in active_alerts(db_session)] == ["CRITICAL"]


class TestAlertPersistenceRules:
    def test_only_one_active_alert_per_bin_and_type_even_at_database_level(self, db_session):
        bin_row = create_bin(db_session)
        first = create_alert_if_absent(
            db_session,
            bin_row.bin_id,
            AlertType.MONITOR,
            fill_percentage=60.0,
            message="first",
            created_at=T0,
        )
        assert first is not None
        db_session.commit()
        second = create_alert_if_absent(
            db_session,
            bin_row.bin_id,
            AlertType.MONITOR,
            fill_percentage=65.0,
            message="second",
            created_at=T0 + timedelta(minutes=1),
        )
        assert second is None

        # Directly inserting another active row violates the partial unique index.
        db_session.add(
            Alert(bin_id="BIN001", alert_type="MONITOR", message="raw duplicate", created_at=T0)
        )
        with pytest.raises(IntegrityError):
            db_session.flush()
        db_session.rollback()

    def test_alert_can_be_recreated_after_resolution_and_keeps_history(self, db_session):
        bin_row = create_bin(db_session)
        create_alert_if_absent(
            db_session, "BIN001", AlertType.MONITOR, fill_percentage=60.0, message="a", created_at=T0
        )
        db_session.commit()
        assert resolve_active_alerts(db_session, "BIN001", resolved_at=T0 + timedelta(minutes=5)) == 1
        db_session.commit()
        again = create_alert_if_absent(
            db_session, "BIN001", AlertType.MONITOR, fill_percentage=62.0, message="b", created_at=T0 + timedelta(minutes=6)
        )
        db_session.commit()
        assert again is not None
        alerts = all_alerts(db_session)
        assert len(alerts) == 2
        assert [alert.resolved_at is not None for alert in alerts] == [True, False]

    def test_reset_on_collection_resolves_everything_and_does_not_change_measured_fields(self, db_session):
        bin_row = create_bin(
            db_session,
            current_status="CRITICAL",
            current_fill_percentage=94.0,
            current_sensor_status="OK",
            last_threshold_status="CRITICAL",
        )
        apply_valid_reading_alerts(db_session, bin_row, BinStatus.CRITICAL, 94.0, T0)
        apply_sensor_error_alerts(db_session, bin_row, SensorStatus.ERROR.value, T0 + timedelta(minutes=1))
        db_session.commit()
        assert len(active_alerts(db_session)) == 2

        resolved = reset_alerts_on_collection(db_session, bin_row, resolved_at=T0 + timedelta(minutes=2))
        db_session.commit()
        assert resolved == 2
        assert active_alerts(db_session) == []
        assert bin_row.last_threshold_status == "NORMAL"
        assert bin_row.current_status == "CRITICAL"
        assert bin_row.current_fill_percentage == 94.0


class TestDeviceAlertReconciliation:
    def _payload(self, **overrides) -> AlertPayload:
        values = {
            "bin_id": "BIN001",
            "alert_type": "MONITOR",
            "fill_percentage": 60.0,
            "message": "Device says monitor",
            "sensor_status": "OK",
            "timestamp": T0.isoformat(),
        }
        values.update(overrides)
        return AlertPayload.model_validate(values)

    def test_matching_threshold_alert_is_created_once(self, db_session):
        bin_row = create_bin(
            db_session,
            current_status="MONITOR",
            current_sensor_status="OK",
            last_threshold_status="MONITOR",
            current_fill_percentage=60.0,
        )
        outcome, alert, _ = reconcile_device_alert(db_session, bin_row, self._payload(), now=T0)
        db_session.commit()
        assert outcome == "created"
        assert alert is not None and alert.message == "Device says monitor"

        outcome, alert, _ = reconcile_device_alert(db_session, bin_row, self._payload(), now=T0)
        assert outcome == "deduplicated"
        assert alert is None
        assert len(all_alerts(db_session)) == 1

    @pytest.mark.parametrize(
        "overrides",
        [
            {"alert_type": "OFFLINE", "fill_percentage": None, "sensor_status": "ERROR"},
            {"alert_type": "CRITICAL", "fill_percentage": 95.0},
        ],
    )
    def test_unsupported_or_mismatched_device_alerts_are_ignored(self, db_session, overrides):
        bin_row = create_bin(
            db_session,
            current_status="MONITOR",
            current_sensor_status="OK",
            last_threshold_status="MONITOR",
            current_fill_percentage=60.0,
        )
        outcome, alert, reason = reconcile_device_alert(
            db_session, bin_row, self._payload(**overrides), now=T0
        )
        db_session.commit()
        assert outcome == "ignored"
        assert alert is None
        assert reason is not None
        assert all_alerts(db_session) == []

    def test_matching_sensor_error_device_alert_is_reconciled(self, db_session):
        bin_row = create_bin(
            db_session,
            current_status="OFFLINE",
            current_sensor_status="NO_ECHO",
            last_threshold_status="MONITOR",
        )
        payload = self._payload(
            alert_type="SENSOR_ERROR",
            fill_percentage=None,
            sensor_status="NO_ECHO",
            message="Sensor fault on device",
        )
        outcome, alert, _ = reconcile_device_alert(db_session, bin_row, payload, now=T0)
        db_session.commit()
        assert outcome == "created"
        assert alert is not None and alert.alert_type == "SENSOR_ERROR"

        outcome, alert, _ = reconcile_device_alert(db_session, bin_row, payload, now=T0)
        assert outcome == "deduplicated"

        # A device alert with a different sensor status than server state is ignored.
        wrong = self._payload(
            alert_type="SENSOR_ERROR",
            fill_percentage=None,
            sensor_status="TIMEOUT",
            message="wrong status",
        )
        bin_row.current_sensor_status = "NO_ECHO"
        assert reconcile_device_alert(db_session, bin_row, wrong, now=T0) == (
            "ignored",
            None,
            "state_mismatch",
        )

    def test_threshold_device_alert_ignored_when_bin_sensor_is_in_error(self, db_session):
        bin_row = create_bin(
            db_session,
            current_status="MONITOR",
            current_sensor_status="ERROR",
            last_threshold_status="MONITOR",
            current_fill_percentage=60.0,
        )
        outcome, alert, reason = reconcile_device_alert(
            db_session, bin_row, self._payload(), now=T0
        )
        assert outcome == "ignored"
        assert alert is None
        assert reason == "state_mismatch"
