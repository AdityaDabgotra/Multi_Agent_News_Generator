import random
from datetime import UTC, datetime, timedelta

import pytest

from meridian.core import FixedClock
from meridian.models import CircuitBreaker, CircuitState, RetryPolicy, backoff_delay

START = datetime(2026, 11, 10, 12, 0, tzinfo=UTC)


def test_backoff_is_exponential_capped_and_jittered() -> None:
    policy = RetryPolicy(max_attempts=5, base_delay_s=2.0, max_delay_s=10.0, jitter_s=1.0)
    rng = random.Random(1)
    first = backoff_delay(1, policy, rng)
    second = backoff_delay(2, policy, rng)
    capped = backoff_delay(6, policy, rng)
    assert 2.0 <= first <= 3.0
    assert 4.0 <= second <= 5.0
    assert 10.0 <= capped <= 11.0


def test_backoff_is_deterministic_with_seeded_rng() -> None:
    policy = RetryPolicy()
    assert backoff_delay(2, policy, random.Random(7)) == backoff_delay(2, policy, random.Random(7))


def test_retry_after_is_honoured_but_capped() -> None:
    policy = RetryPolicy(base_delay_s=1.0, max_delay_s=20.0, jitter_s=0.0)
    rng = random.Random(0)
    assert backoff_delay(1, policy, rng, retry_after_s=8.0) == 8.0
    assert backoff_delay(1, policy, rng, retry_after_s=500.0) == 20.0


def test_retry_policy_validation() -> None:
    with pytest.raises(ValueError):
        RetryPolicy(max_attempts=0)
    with pytest.raises(ValueError):
        RetryPolicy(base_delay_s=-1)
    with pytest.raises(ValueError):
        backoff_delay(0, RetryPolicy(), random.Random(0))


def make_breaker(clock: FixedClock, **kwargs: float) -> CircuitBreaker:
    return CircuitBreaker(clock=clock, **kwargs)  # type: ignore[arg-type]


def test_opens_after_consecutive_failures() -> None:
    clock = FixedClock(START)
    breaker = make_breaker(clock, failure_threshold=3)
    assert breaker.state is CircuitState.CLOSED
    for _ in range(2):
        breaker.record_failure()
    assert breaker.allow()
    breaker.record_failure()
    assert breaker.state is CircuitState.OPEN
    assert not breaker.allow()


def test_success_resets_consecutive_counter() -> None:
    breaker = make_breaker(FixedClock(START), failure_threshold=3)
    breaker.record_failure()
    breaker.record_failure()
    breaker.record_success()
    breaker.record_failure()
    breaker.record_failure()
    assert breaker.state is CircuitState.CLOSED


def test_opens_on_failure_rate_over_window() -> None:
    breaker = make_breaker(
        FixedClock(START), failure_threshold=100, window_size=10, min_calls=10, failure_rate=0.5
    )
    for i in range(10):
        (breaker.record_failure if i % 2 == 0 else breaker.record_success)()
    assert breaker.state is CircuitState.OPEN


def test_rate_trip_needs_minimum_calls() -> None:
    breaker = make_breaker(
        FixedClock(START), failure_threshold=100, window_size=10, min_calls=10, failure_rate=0.5
    )
    for _ in range(4):
        breaker.record_failure()
    assert breaker.state is CircuitState.CLOSED


def test_half_open_allows_exactly_one_probe_then_closes_on_success() -> None:
    clock = FixedClock(START)
    breaker = make_breaker(clock, failure_threshold=1, recovery_s=30)
    breaker.record_failure()
    assert not breaker.allow()
    clock.advance(timedelta(seconds=31))
    assert breaker.state is CircuitState.HALF_OPEN
    assert breaker.allow() is True  # the probe
    assert breaker.allow() is False  # no second concurrent probe
    breaker.record_success()
    assert breaker.state is CircuitState.CLOSED
    assert breaker.allow()


def test_failed_probe_reopens_and_restarts_recovery_timer() -> None:
    clock = FixedClock(START)
    breaker = make_breaker(clock, failure_threshold=1, recovery_s=30)
    breaker.record_failure()
    clock.advance(timedelta(seconds=31))
    assert breaker.allow()
    breaker.record_failure()
    assert breaker.state is CircuitState.OPEN
    clock.advance(timedelta(seconds=10))
    assert breaker.state is CircuitState.OPEN
    clock.advance(timedelta(seconds=25))
    assert breaker.state is CircuitState.HALF_OPEN


def test_breaker_argument_validation() -> None:
    with pytest.raises(ValueError):
        CircuitBreaker(failure_threshold=0)
    with pytest.raises(ValueError):
        CircuitBreaker(failure_rate=0)
