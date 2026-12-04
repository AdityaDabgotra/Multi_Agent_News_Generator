"""Per-host request pacing (a minimum interval between requests to the same host)."""

from __future__ import annotations

import asyncio
import time
from collections.abc import Awaitable, Callable


class Pacer:
    """Reserve the next request slot for a host and sleep until it arrives.

    The slot is reserved synchronously before any ``await``, so concurrent callers for the same
    host are spaced out correctly. Time and sleeping are injectable for deterministic tests.
    """

    def __init__(
        self,
        *,
        monotonic: Callable[[], float] = time.monotonic,
        sleep: Callable[[float], Awaitable[None]] = asyncio.sleep,
    ) -> None:
        self._monotonic = monotonic
        self._sleep = sleep
        self._next_slot: dict[str, float] = {}

    async def wait(self, host: str, min_interval_s: float) -> float:
        """Wait for this host's next slot; returns the seconds waited."""
        now = self._monotonic()
        slot = max(now, self._next_slot.get(host, now))
        self._next_slot[host] = slot + max(min_interval_s, 0.0)
        delay = slot - now
        if delay > 0:
            await self._sleep(delay)
        return max(delay, 0.0)
