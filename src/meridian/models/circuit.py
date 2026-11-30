"""Circuit breaker (blueprint 8.2): stop hammering a failing provider, probe to recover.

Opens after ``failure_threshold`` consecutive failures, or when the failure rate over the last
``window_size`` calls reaches ``failure_rate`` (with at least ``min_calls`` observed). After
``recovery_s`` it moves to HALF_OPEN and lets exactly one probe call through.
"""

from __future__ import annotations

import threading
from collections import deque
from datetime import datetime
from enum import StrEnum

from meridian.core.clock import Clock, SystemClock


class CircuitState(StrEnum):
    CLOSED = "closed"
    OPEN = "open"
    HALF_OPEN = "half_open"


class CircuitBreaker:
    def __init__(
        self,
        *,
        failure_threshold: int = 5,
        window_size: int = 20,
        min_calls: int = 10,
        failure_rate: float = 0.5,
        recovery_s: float = 30.0,
        clock: Clock | None = None,
    ) -> None:
        if failure_threshold < 1 or window_size < 1 or min_calls < 1:
            raise ValueError("thresholds must be >= 1")
        if not 0.0 < failure_rate <= 1.0:
            raise ValueError("failure_rate must be in (0, 1]")
        self._failure_threshold = failure_threshold
        self._min_calls = min_calls
        self._failure_rate = failure_rate
        self._recovery_s = recovery_s
        self._clock = clock or SystemClock()
        self._window: deque[bool] = deque(maxlen=window_size)  # True = success
        self._consecutive_failures = 0
        self._state = CircuitState.CLOSED
        self._opened_at: datetime | None = None
        self._probe_in_flight = False
        self._lock = threading.Lock()

    @property
    def state(self) -> CircuitState:
        with self._lock:
            self._maybe_half_open()
            return self._state

    def allow(self) -> bool:
        """May a call be made right now? In HALF_OPEN only one probe at a time is allowed."""
        with self._lock:
            self._maybe_half_open()
            if self._state is CircuitState.CLOSED:
                return True
            if self._state is CircuitState.HALF_OPEN and not self._probe_in_flight:
                self._probe_in_flight = True
                return True
            return False

    def record_success(self) -> None:
        with self._lock:
            if self._state is CircuitState.HALF_OPEN:
                self._reset()
                return
            self._consecutive_failures = 0
            self._window.append(True)
            self._maybe_trip()

    def record_failure(self) -> None:
        with self._lock:
            if self._state is CircuitState.HALF_OPEN:
                self._open()
                return
            self._consecutive_failures += 1
            self._window.append(False)
            self._maybe_trip()

    # ---- internals (lock held) -------------------------------------------------------------
    def _maybe_trip(self) -> None:
        failures = sum(1 for ok in self._window if not ok)
        rate_trip = (
            len(self._window) >= self._min_calls
            and failures / len(self._window) >= self._failure_rate
        )
        if self._consecutive_failures >= self._failure_threshold or rate_trip:
            self._open()

    def _maybe_half_open(self) -> None:
        if self._state is CircuitState.OPEN and self._opened_at is not None:
            elapsed = (self._clock.now() - self._opened_at).total_seconds()
            if elapsed >= self._recovery_s:
                self._state = CircuitState.HALF_OPEN
                self._probe_in_flight = False

    def _open(self) -> None:
        self._state = CircuitState.OPEN
        self._opened_at = self._clock.now()
        self._probe_in_flight = False

    def _reset(self) -> None:
        self._state = CircuitState.CLOSED
        self._consecutive_failures = 0
        self._window.clear()
        self._opened_at = None
        self._probe_in_flight = False
