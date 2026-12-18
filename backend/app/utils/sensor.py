"""Ultrasonic sensor calculations and noise filtering.

The HC-SR04 echo pulse width is converted to distance with the speed of sound:

    distance_cm = (echo_time_us * 0.0343) / 2

Fill percentage is derived from the configured bin depth:

    fill_percentage = ((bin_depth_cm - distance_cm) / bin_depth_cm) * 100

The result is clamped to [0, 100]. Readings outside the configured sensor range
are rejected instead of being interpreted as a full bin.
"""

from __future__ import annotations

import math
import statistics
from collections.abc import Sequence

SPEED_OF_SOUND_CM_PER_US = 0.0343
MIN_SENSOR_RANGE_CM = 2.0
MAX_SENSOR_RANGE_CM = 400.0
DEFAULT_SENSOR_MIN_CM = MIN_SENSOR_RANGE_CM
DEFAULT_SENSOR_MARGIN_CM = 5.0


class SensorReadingError(ValueError):
    """Base error for a measurement that cannot be used as valid telemetry."""

    code = "ERROR"


class OutOfRangeError(SensorReadingError):
    """Distance is outside the configured sensor range."""

    code = "OUT_OF_RANGE"


class InvalidEchoError(SensorReadingError):
    """Echo pulse duration is missing or not a positive finite number."""

    code = "ERROR"


def _finite_number(value: float, name: str) -> float:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise ValueError(f"{name} must be a number")
    number = float(value)
    if not math.isfinite(number):
        raise ValueError(f"{name} must be finite")
    return number


def calculate_distance_cm(
    echo_time_us: float,
    speed_of_sound_cm_per_us: float = SPEED_OF_SOUND_CM_PER_US,
) -> float:
    """Convert an HC-SR04 echo pulse width (microseconds) to centimetres.

    Returns a value rounded to two decimals. Raises ``InvalidEchoError`` for
    missing, zero, negative, non-finite or unreasonably large echo times.
    """
    if isinstance(echo_time_us, bool) or not isinstance(echo_time_us, (int, float)):
        raise InvalidEchoError("echo_time_us is missing or not a number")
    echo = float(echo_time_us)
    speed = _finite_number(speed_of_sound_cm_per_us, "speed_of_sound_cm_per_us")
    if not math.isfinite(echo) or echo <= 0:
        raise InvalidEchoError("echo_time_us must be a positive finite number")
    if speed <= 0:
        raise ValueError("speed_of_sound_cm_per_us must be positive")

    # 400 cm * 2 / 0.0343 us ~= 23,324 us; allow generous headroom for noise.
    if echo > 100_000.0:
        raise InvalidEchoError("echo_time_us exceeds the measurable pulse width")

    return round((echo * speed) / 2.0, 2)


def calculate_fill_percentage(
    distance_cm: float,
    bin_depth_cm: float,
    sensor_min_cm: float = DEFAULT_SENSOR_MIN_CM,
    sensor_max_cm: float | None = None,
) -> float:
    """Calculate clamped fill percentage from a valid distance measurement.

    ``distance_cm`` must fall within ``[sensor_min_cm, sensor_max_cm]``; by
    default the upper bound is the bin depth. Empty readings slightly above the
    usable bin depth are accepted when ``sensor_max_cm > bin_depth_cm`` and
    clamp to 0 %. Raises ``OutOfRangeError`` for out-of-range measurements and
    ``ValueError`` for invalid configuration.
    """
    distance = _finite_number(distance_cm, "distance_cm")
    depth = _finite_number(bin_depth_cm, "bin_depth_cm")
    minimum = _finite_number(sensor_min_cm, "sensor_min_cm")
    maximum = _finite_number(
        depth if sensor_max_cm is None else sensor_max_cm, "sensor_max_cm"
    )

    if depth <= 0:
        raise ValueError("bin_depth_cm must be greater than zero")
    if minimum < 0:
        raise ValueError("sensor_min_cm must not be negative")
    if maximum <= minimum:
        raise ValueError("sensor_max_cm must be greater than sensor_min_cm")
    if distance < minimum or distance > maximum:
        raise OutOfRangeError(
            f"distance {distance} cm is outside configured sensor range "
            f"[{minimum}, {maximum}] cm"
        )

    fill = ((depth - distance) / depth) * 100.0
    fill = min(100.0, max(0.0, fill))
    return round(fill, 2)


def median_filter(samples: Sequence[float], window_size: int | None = None) -> float:
    """Return the median of the latest ``window_size`` finite samples.

    Used by the firmware, simulator and backend ingestion pipeline to suppress
    ultrasonic noise. Empty input, non-finite values or a non-positive window
    raise ``ValueError``.
    """
    if not samples:
        raise ValueError("median_filter requires at least one sample")
    values = [_finite_number(sample, "sample") for sample in samples]

    if window_size is not None:
        if isinstance(window_size, bool) or not isinstance(window_size, int) or window_size < 1:
            raise ValueError("window_size must be a positive integer")
        values = values[-window_size:]

    return round(float(statistics.median(values)), 2)


def distance_to_fill(
    echo_time_us: float,
    bin_depth_cm: float,
    sensor_min_cm: float = DEFAULT_SENSOR_MIN_CM,
    sensor_max_cm: float | None = None,
) -> tuple[float, float]:
    """Convenience pipeline: echo time -> (distance_cm, fill_percentage)."""
    distance = calculate_distance_cm(echo_time_us)
    fill = calculate_fill_percentage(distance, bin_depth_cm, sensor_min_cm, sensor_max_cm)
    return distance, fill
