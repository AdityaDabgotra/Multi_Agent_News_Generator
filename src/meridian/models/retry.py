"""Retry/backoff policy with injectable randomness (deterministic in tests)."""

from __future__ import annotations

import random
from dataclasses import dataclass


@dataclass(frozen=True, slots=True)
class RetryPolicy:
    max_attempts: int = 3  # provider attempts per model (the first try counts)
    base_delay_s: float = 2.0
    max_delay_s: float = 30.0
    jitter_s: float = 1.0

    def __post_init__(self) -> None:
        if self.max_attempts < 1:
            raise ValueError("max_attempts must be >= 1")
        if min(self.base_delay_s, self.max_delay_s, self.jitter_s) < 0:
            raise ValueError("delays must be >= 0")


def backoff_delay(
    attempt: int,
    policy: RetryPolicy,
    rng: random.Random,
    *,
    retry_after_s: float | None = None,
) -> float:
    """Delay before retry number ``attempt`` (1 = first retry): exponential, capped, plus jitter.

    If the provider supplied ``retry_after_s`` it is honoured (still capped by max_delay_s).
    """
    if attempt < 1:
        raise ValueError("attempt must be >= 1")
    delay = min(policy.max_delay_s, policy.base_delay_s * (2 ** (attempt - 1)))
    if retry_after_s is not None:
        delay = max(delay, min(retry_after_s, policy.max_delay_s))
    jitter: float = rng.uniform(0.0, policy.jitter_s)
    return float(delay + jitter)
