"""Unit tests for ultrasonic distance, fill percentage and median filtering."""

from __future__ import annotations

import math

import pytest

from app.utils.sensor import (
    InvalidEchoError,
    OutOfRangeError,
    calculate_distance_cm,
    calculate_fill_percentage,
    distance_to_fill,
    median_filter,
)


class TestDistanceCalculation:
    @pytest.mark.parametrize(
        ("echo_us", "expected_cm"),
        [
            (1000, 17.15),  # (1000 * 0.0343) / 2
            (580, 9.95),
            (2000, 34.3),
            (200, 3.43),
            (20_000, 343.0),
        ],
    )
    def test_echo_time_converted_with_documented_formula(self, echo_us, expected_cm):
        assert calculate_distance_cm(echo_us) == pytest.approx(expected_cm, abs=0.01)

    def test_formula_is_exactly_echo_times_speed_over_two(self):
        echo = 1234
        expected = round((echo * 0.0343) / 2, 2)
        assert calculate_distance_cm(echo) == expected

    @pytest.mark.parametrize(
        "bad_echo",
        [0, -1, -0.0001, None, float("nan"), float("inf"), float("-inf"), True, "1000", 100_001],
    )
    def test_invalid_echo_times_are_rejected(self, bad_echo):
        with pytest.raises(InvalidEchoError):
            calculate_distance_cm(bad_echo)  # type: ignore[arg-type]

    def test_echo_time_just_below_limit_is_accepted(self):
        assert calculate_distance_cm(100_000) > 0

    def test_invalid_speed_of_sound_is_rejected(self):
        with pytest.raises(ValueError):
            calculate_distance_cm(1000, speed_of_sound_cm_per_us=0)
        with pytest.raises(ValueError):
            calculate_distance_cm(1000, speed_of_sound_cm_per_us=float("nan"))


class TestFillPercentage:
    def test_documented_example_30cm_depth_10cm_distance_is_66_67_percent(self):
        assert calculate_fill_percentage(10.0, 30.0) == 66.67

    @pytest.mark.parametrize(
        ("distance_cm", "emergency_min", "expected"),
        [
            (30.0, 2.0, 0.0),  # at bin depth -> empty
            (35.0, 2.0, 0.0),  # empty margin above depth clamps to 0, never negative
            (2.0, 2.0, 93.33),  # minimum sensor distance, clamped below 100
            (0.0, 0.0, 100.0),  # zero-calibration configuration reaches 100
            (15.0, 2.0, 50.0),
        ],
    )
    def test_fill_is_derived_and_clamped_between_zero_and_hundred(
        self, distance_cm, emergency_min, expected
    ):
        assert (
            calculate_fill_percentage(
                distance_cm, 30.0, sensor_min_cm=emergency_min, sensor_max_cm=35.0
            )
            == expected
        )

    def test_result_never_negative_or_above_100(self):
        assert calculate_fill_percentage(34.99, 30.0, 2.0, 35.0) == 0.0
        assert calculate_fill_percentage(0.0, 30.0, 0.0, 35.0) == 100.0

    def test_out_of_range_readings_are_rejected_not_treated_as_full(self):
        with pytest.raises(OutOfRangeError):
            calculate_fill_percentage(1.99, 30.0, 2.0, 35.0)
        with pytest.raises(OutOfRangeError):
            calculate_fill_percentage(35.01, 30.0, 2.0, 35.0)
        with pytest.raises(OutOfRangeError):
            calculate_fill_percentage(30.5, 30.0)  # default max equals bin depth

    @pytest.mark.parametrize("bad_distance", [None, float("nan"), float("inf"), -1.0, True, "10"])
    def test_missing_or_invalid_distance_values_are_rejected(self, bad_distance):
        with pytest.raises(ValueError):
            calculate_fill_percentage(bad_distance, 30.0)  # type: ignore[arg-type]

    @pytest.mark.parametrize("bad_depth", [0, -5, float("nan"), float("inf"), None, True])
    def test_invalid_bin_depth_is_rejected(self, bad_depth):
        with pytest.raises(ValueError):
            calculate_fill_percentage(10.0, bad_depth)  # type: ignore[arg-type]

    @pytest.mark.parametrize(("minimum", "maximum"), [(5.0, 5.0), (10.0, 5.0), (-1.0, 5.0)])
    def test_invalid_sensor_range_configuration_is_rejected(self, minimum, maximum):
        with pytest.raises(ValueError):
            calculate_fill_percentage(4.0, 30.0, minimum, maximum)

    def test_distance_to_fill_pipeline(self):
        distance, fill = distance_to_fill(1166, 30.0, 2.0, 35.0)
        assert distance == pytest.approx(20.0, abs=0.01)
        assert fill == pytest.approx(33.33, abs=0.01)


class TestMedianFilter:
    def test_odd_number_of_samples_returns_middle_value(self):
        assert median_filter([12.0, 10.0, 11.0]) == 11.0

    def test_even_number_of_samples_returns_mean_of_middle_two(self):
        assert median_filter([1.0, 2.0, 3.0, 4.0]) == 2.5

    def test_window_uses_only_latest_samples(self):
        assert median_filter([1.0, 2.0, 3.0, 4.0, 100.0], window_size=3) == 4.0

    def test_window_larger_than_samples_uses_all_samples(self):
        assert median_filter([10.0, 30.0, 20.0], window_size=10) == 20.0

    def test_spike_is_suppressed_by_median(self):
        noisy = [49.0, 50.0, 50.5, 51.0, 95.0]
        assert median_filter(noisy, window_size=5) == 50.5

    @pytest.mark.parametrize("bad_window", [0, -1, 1.5, True])
    def test_invalid_window_size_is_rejected(self, bad_window):
        with pytest.raises(ValueError):
            median_filter([1.0, 2.0], window_size=bad_window)

    def test_empty_samples_are_rejected(self):
        with pytest.raises(ValueError):
            median_filter([])

    @pytest.mark.parametrize("bad_sample", [float("nan"), float("inf"), -float("inf")])
    def test_non_finite_samples_are_rejected(self, bad_sample):
        with pytest.raises(ValueError):
            median_filter([1.0, bad_sample, 2.0])

    def test_result_is_rounded_to_two_decimals(self):
        assert median_filter([1.111, 2.222, 3.333]) == round(2.222, 2)
        assert math.isfinite(median_filter([1.0, 2.0, 3.0]))
