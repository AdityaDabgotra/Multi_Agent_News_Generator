"""Budget Governor (blueprint 13.2, service S09).

Reserve-before-spend accounting for LLM calls, tokens and tool calls, plus a depth limit, a
deadline and a global kill switch. Budgets are hierarchical (investigation -> claim -> node): a
reservation at a child is also reserved at every ancestor, atomically (rolled back on failure).

This module is pure Python (no I/O). Limits are HARD: exceeding one raises an exception that the
orchestrator turns into graceful termination with partial results, never silent continuation.
"""

from __future__ import annotations

import threading
from collections.abc import Mapping
from dataclasses import dataclass
from datetime import datetime, timedelta
from enum import StrEnum
from pathlib import Path
from types import TracebackType
from typing import Any, Self

import yaml

from meridian.core.clock import Clock, SystemClock
from meridian.core.errors import ConfigError, MeridianError


class Resource(StrEnum):
    LLM_CALLS = "llm_calls"
    TOKENS = "tokens"
    TOOL_CALLS = "tool_calls"
    DEPTH = "depth"


class BudgetError(MeridianError):
    """Base class for budget-related stops."""


class BudgetExceeded(BudgetError):
    def __init__(self, resource: Resource, requested: int, remaining: int, scope: str) -> None:
        super().__init__(
            f"{scope}: cannot reserve {requested} {resource.value}; {remaining} remaining"
        )
        self.resource = resource
        self.requested = requested
        self.remaining = remaining
        self.scope = scope


class DeadlineExceeded(BudgetError):
    def __init__(self, scope: str) -> None:
        super().__init__(f"{scope}: deadline exceeded")
        self.scope = scope


class KillSwitchEngaged(BudgetError):
    def __init__(self, reason: str) -> None:
        super().__init__(f"kill switch engaged: {reason}")
        self.reason = reason


@dataclass(frozen=True, slots=True)
class BudgetLimits:
    max_llm_calls: int
    max_tokens: int
    max_tool_calls: int
    max_depth: int
    max_duration_s: float
    max_parallel: int = 1

    def __post_init__(self) -> None:
        for name in ("max_llm_calls", "max_tokens", "max_tool_calls", "max_depth", "max_parallel"):
            if getattr(self, name) < 0:
                raise ValueError(f"{name} must be >= 0")
        if self.max_duration_s < 0:
            raise ValueError("max_duration_s must be >= 0")

    def limit_for(self, resource: Resource) -> int:
        return {
            Resource.LLM_CALLS: self.max_llm_calls,
            Resource.TOKENS: self.max_tokens,
            Resource.TOOL_CALLS: self.max_tool_calls,
            Resource.DEPTH: self.max_depth,
        }[resource]

    def split(self, parts: int) -> BudgetLimits:
        """An equal slice for one of ``parts`` siblings (depth, duration and parallelism kept)."""
        if parts < 1:
            raise ValueError("parts must be >= 1")
        return BudgetLimits(
            max_llm_calls=self.max_llm_calls // parts,
            max_tokens=self.max_tokens // parts,
            max_tool_calls=self.max_tool_calls // parts,
            max_depth=self.max_depth,
            max_duration_s=self.max_duration_s,
            max_parallel=self.max_parallel,
        )


# Design defaults from blueprint 13.2. They are hypotheses to be tuned from measurements.
PROFILES: dict[str, BudgetLimits] = {
    "lightweight": BudgetLimits(10, 30_000, 8, 1, 120, 2),
    "standard": BudgetLimits(60, 250_000, 40, 2, 600, 4),
    "breaking": BudgetLimits(150, 600_000, 120, 3, 1_200, 8),
    "deep": BudgetLimits(500, 2_500_000, 400, 4, 7_200, 8),
}

_PROFILE_INT_FIELDS = ("max_llm_calls", "max_tokens", "max_tool_calls", "max_depth", "max_parallel")
_PROFILE_FIELDS = (*_PROFILE_INT_FIELDS, "max_duration_s")


def _parse_profile_limits(name: str, raw: Any) -> BudgetLimits:
    if not isinstance(raw, dict):
        raise ConfigError(f"profile {name!r} must be a mapping")
    unknown = set(raw) - set(_PROFILE_FIELDS)
    if unknown:
        raise ConfigError(f"profile {name!r} has unknown keys: {sorted(unknown)}")
    missing = [field for field in _PROFILE_FIELDS if field not in raw]
    if missing:
        raise ConfigError(f"profile {name!r} missing keys: {missing}")
    parsed_ints: dict[str, int] = {}
    for field in _PROFILE_INT_FIELDS:
        val = raw[field]
        if isinstance(val, bool) or not isinstance(val, int):
            raise ConfigError(f"profile {name!r} field {field} must be an integer")
        parsed_ints[field] = val
    dur = raw["max_duration_s"]
    if isinstance(dur, bool) or not isinstance(dur, (int, float)):
        raise ConfigError(f"profile {name!r} field max_duration_s must be a number")
    try:
        return BudgetLimits(
            max_llm_calls=parsed_ints["max_llm_calls"],
            max_tokens=parsed_ints["max_tokens"],
            max_tool_calls=parsed_ints["max_tool_calls"],
            max_depth=parsed_ints["max_depth"],
            max_duration_s=float(dur),
            max_parallel=parsed_ints["max_parallel"],
        )
    except ValueError as exc:
        raise ConfigError(f"invalid limits in profile {name!r}: {exc}") from exc


def load_profiles(path: str | Path) -> dict[str, BudgetLimits]:
    """Load and validate investigation budget profiles from YAML."""
    file = Path(path)
    try:
        raw: Any = yaml.safe_load(file.read_text(encoding="utf-8"))
    except FileNotFoundError as exc:
        raise ConfigError(f"profiles file not found: {file}") from exc
    except yaml.YAMLError as exc:
        raise ConfigError(f"profiles file is not valid YAML: {file}") from exc
    if not isinstance(raw, dict):
        raise ConfigError("profiles file must contain a mapping at the top level")
    unknown_top = set(raw) - {"version", "profiles"}
    if unknown_top:
        raise ConfigError(f"profiles file has unknown keys: {sorted(unknown_top)}")
    raw_profiles = raw.get("profiles")
    if not isinstance(raw_profiles, dict) or not raw_profiles:
        raise ConfigError("profiles file must contain a non-empty 'profiles' mapping")
    profiles: dict[str, BudgetLimits] = {}
    for name, entry in raw_profiles.items():
        if not isinstance(name, str) or not name.strip():
            raise ConfigError("profile names must be non-empty strings")
        profiles[name] = _parse_profile_limits(name, entry)
    return profiles


def profile_limits(name: str, profiles: Mapping[str, BudgetLimits] | None = None) -> BudgetLimits:
    """Look up a named profile or raise ConfigError."""
    table = PROFILES if profiles is None else profiles
    if name not in table:
        raise ConfigError(f"unknown profile {name!r}; expected one of {sorted(table)}")
    return table[name]


class KillSwitch:
    """Shared emergency stop. Engaging it makes every governor refuse new reservations."""

    def __init__(self) -> None:
        self._engaged = False
        self._reason = ""
        self._lock = threading.Lock()

    def engage(self, reason: str) -> None:
        with self._lock:
            self._engaged, self._reason = True, reason

    def disengage(self) -> None:
        with self._lock:
            self._engaged, self._reason = False, ""

    @property
    def engaged(self) -> bool:
        return self._engaged

    @property
    def reason(self) -> str:
        return self._reason


@dataclass(frozen=True, slots=True)
class BudgetSnapshot:
    scope: str
    used: dict[Resource, int]
    reserved: dict[Resource, int]
    remaining: dict[Resource, int]
    overrun: dict[Resource, int]
    seconds_remaining: float


_COUNTED = (Resource.LLM_CALLS, Resource.TOKENS, Resource.TOOL_CALLS)


class BudgetGovernor:
    def __init__(
        self,
        limits: BudgetLimits,
        *,
        name: str = "investigation",
        clock: Clock | None = None,
        kill_switch: KillSwitch | None = None,
        parent: BudgetGovernor | None = None,
    ) -> None:
        self.name = name
        self.limits = limits
        self._clock: Clock = clock or (parent._clock if parent is not None else SystemClock())
        self._kill: KillSwitch = kill_switch or (
            parent._kill if parent is not None else KillSwitch()
        )
        self._parent = parent
        self._lock = threading.RLock()
        self._used = dict.fromkeys(_COUNTED, 0)
        self._reserved = dict.fromkeys(_COUNTED, 0)
        self._started = self._clock.now()
        own_deadline = self._started + timedelta(seconds=limits.max_duration_s)
        self._deadline: datetime = (
            min(own_deadline, parent._deadline) if parent is not None else own_deadline
        )

    # ---- structure -------------------------------------------------------------------------
    @property
    def kill_switch(self) -> KillSwitch:
        return self._kill

    def child(self, name: str, limits: BudgetLimits) -> BudgetGovernor:
        return BudgetGovernor(limits, name=f"{self.name}/{name}", parent=self)

    def _chain(self) -> list[BudgetGovernor]:
        chain: list[BudgetGovernor] = []
        node: BudgetGovernor | None = self
        while node is not None:
            chain.append(node)
            node = node._parent
        return chain

    # ---- state -----------------------------------------------------------------------------
    def remaining(self, resource: Resource) -> int:
        if resource is Resource.DEPTH:
            return self.limits.max_depth
        with self._lock:
            limit = self.limits.limit_for(resource)
            return max(0, limit - self._used[resource] - self._reserved[resource])

    def seconds_remaining(self) -> float:
        return max(0.0, (self._deadline - self._clock.now()).total_seconds())

    def exhausted(self) -> bool:
        """True when no further LLM call could be reserved (used for graceful termination)."""
        return (
            self._kill.engaged
            or self.seconds_remaining() <= 0
            or any(g.remaining(Resource.LLM_CALLS) <= 0 for g in self._chain())
        )

    def snapshot(self) -> BudgetSnapshot:
        with self._lock:
            used = {r: self._used[r] for r in _COUNTED}
            reserved = {r: self._reserved[r] for r in _COUNTED}
            overrun = {r: max(0, self._used[r] - self.limits.limit_for(r)) for r in _COUNTED}
            remaining = {r: self.remaining(r) for r in _COUNTED}
        return BudgetSnapshot(
            self.name, used, reserved, remaining, overrun, self.seconds_remaining()
        )

    # ---- checks ----------------------------------------------------------------------------
    def check_alive(self) -> None:
        if self._kill.engaged:
            raise KillSwitchEngaged(self._kill.reason)
        for governor in self._chain():
            if self._clock.now() >= governor._deadline:
                raise DeadlineExceeded(governor.name)

    def check_depth(self, depth: int) -> None:
        if depth > self.limits.max_depth:
            raise BudgetExceeded(Resource.DEPTH, depth, self.limits.max_depth, self.name)

    # ---- reserve / commit / release --------------------------------------------------------
    def reserve(self, resource: Resource, amount: int = 1) -> Reservation:
        """Reserve ``amount`` at this governor and every ancestor, or raise without side effects."""
        if resource is Resource.DEPTH:
            raise ValueError("use check_depth() for depth")
        if amount < 0:
            raise ValueError("amount must be >= 0")
        self.check_alive()
        taken: list[BudgetGovernor] = []
        try:
            for governor in self._chain():
                with governor._lock:
                    remaining = governor.remaining(resource)
                    if amount > remaining:
                        raise BudgetExceeded(resource, amount, remaining, governor.name)
                    governor._reserved[resource] += amount
                taken.append(governor)
        except BudgetExceeded:
            for governor in taken:
                with governor._lock:
                    governor._reserved[resource] -= amount
            raise
        return Reservation(resource, amount, taken)

    def try_reserve(self, resource: Resource, amount: int = 1) -> Reservation | None:
        """Like reserve() but returns None instead of raising a BudgetError."""
        try:
            return self.reserve(resource, amount)
        except BudgetError:
            return None


class Reservation:
    """A held reservation. Commit with the actual amount, or release; a ``with`` block releases
    automatically if neither happened (so a crashed call never leaks reserved budget)."""

    def __init__(self, resource: Resource, amount: int, governors: list[BudgetGovernor]) -> None:
        self.resource = resource
        self.amount = amount
        self._governors = governors
        self._done = False

    @property
    def done(self) -> bool:
        return self._done

    def commit(self, actual: int | None = None) -> None:
        """Convert the reservation into usage. ``actual`` may differ from the reserved amount
        (token counts are only known after the call); any overrun is recorded, not hidden."""
        if self._done:
            raise RuntimeError("reservation already settled")
        spent = self.amount if actual is None else actual
        if spent < 0:
            raise ValueError("actual must be >= 0")
        for governor in self._governors:
            with governor._lock:
                governor._reserved[self.resource] -= self.amount
                governor._used[self.resource] += spent
        self._done = True

    def release(self) -> None:
        """Give the reservation back (the work was not performed)."""
        if self._done:
            return
        for governor in self._governors:
            with governor._lock:
                governor._reserved[self.resource] -= self.amount
        self._done = True

    def __enter__(self) -> Self:
        return self

    def __exit__(
        self,
        exc_type: type[BaseException] | None,
        exc: BaseException | None,
        tb: TracebackType | None,
    ) -> None:
        if not self._done:
            self.release()
