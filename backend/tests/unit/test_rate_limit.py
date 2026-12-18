"""Unit tests for the authentication rate limiter."""

from __future__ import annotations

import pytest

from app.security.rate_limit import SlidingWindowLimiter


class FakeClock:
    def __init__(self) -> None:
        self.now = 1000.0

    def __call__(self) -> float:
        return self.now

    def advance(self, seconds: float) -> None:
        self.now += seconds


class TestSlidingWindowLimiter:
    def test_allows_up_to_max_then_blocks(self):
        clock = FakeClock()
        limiter = SlidingWindowLimiter(3, 60, clock=clock)
        assert [limiter.check("ip")[0] for _ in range(3)] == [True, True, True]
        allowed, retry_after = limiter.check("ip")
        assert allowed is False
        assert retry_after == pytest.approx(60)

    def test_window_slides(self):
        clock = FakeClock()
        limiter = SlidingWindowLimiter(2, 10, clock=clock)
        assert limiter.check("ip")[0]
        clock.advance(5)
        assert limiter.check("ip")[0]
        assert limiter.check("ip")[0] is False
        clock.advance(5.1)  # first hit left the window
        assert limiter.check("ip")[0] is True

    def test_keys_are_independent(self):
        limiter = SlidingWindowLimiter(1, 10, clock=FakeClock())
        assert limiter.check("a")[0]
        assert limiter.check("b")[0]
        assert limiter.check("a")[0] is False

    def test_reset_clears_state(self):
        limiter = SlidingWindowLimiter(1, 10, clock=FakeClock())
        assert limiter.check("a")[0]
        limiter.reset()
        assert limiter.check("a")[0]

    @pytest.mark.parametrize("max_requests,window", [(0, 10), (1, 0), (-1, 10)])
    def test_invalid_configuration(self, max_requests, window):
        with pytest.raises(ValueError):
            SlidingWindowLimiter(max_requests, window)
