"""Unit tests for MQTT topic validation."""

from __future__ import annotations

import pytest

from app.mqtt.topics import (
    ALERT_TOPIC_FILTER,
    DATA_TOPIC_FILTER,
    alert_topic,
    data_topic,
    parse_topic,
    validate_bin_id,
)


def test_topic_filters_match_required_subscriptions():
    assert DATA_TOPIC_FILTER == "smartwaste/bin/+/data"
    assert ALERT_TOPIC_FILTER == "smartwaste/bin/+/alert"


@pytest.mark.parametrize(
    ("topic", "bin_id", "kind"),
    [
        ("smartwaste/bin/BIN001/data", "BIN001", "data"),
        ("smartwaste/bin/BIN005/alert", "BIN005", "alert"),
        ("smartwaste/bin/bin-01_A/data", "bin-01_A", "data"),
    ],
)
def test_valid_topics_are_parsed(topic, bin_id, kind):
    parsed = parse_topic(topic)
    assert parsed is not None
    assert parsed.bin_id == bin_id
    assert parsed.kind == kind
    assert parsed.topic == topic


@pytest.mark.parametrize(
    "topic",
    [
        "",
        "smartwaste/bin/BIN001",
        "smartwaste/bin/BIN001/status",
        "smartwaste/bin/+/data",
        "smartwaste/bin/BIN001/data/extra",
        "smartwaste/bins/BIN001/data",
        "smartwaste/bin//data",
        "smartwaste/bin/-BIN001/data",
        "smartwaste/bin/BIN 001/data",
        "smartwaste/bin/BIN001/alert/",
        "other/BIN001/data",
        None,
        123,
    ],
)
def test_invalid_topics_are_rejected(topic):
    assert parse_topic(topic) is None  # type: ignore[arg-type]


def test_bin_id_validation_and_topic_builders():
    assert data_topic("BIN001") == "smartwaste/bin/BIN001/data"
    assert alert_topic("BIN002") == "smartwaste/bin/BIN002/alert"
    assert validate_bin_id("A" * 32) == "A" * 32
    for bad in ("", "A" * 33, "../BIN001", "BIN/001", "BIN 001", "bin.001", "-bin"):
        with pytest.raises(ValueError):
            validate_bin_id(bad)
        with pytest.raises(ValueError):
            data_topic(bad)
