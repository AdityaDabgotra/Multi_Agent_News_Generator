"""Core utilities (ids, clock, errors). No dependency on other meridian packages."""

from meridian.core.budget import (
    PROFILES,
    BudgetError,
    BudgetExceeded,
    BudgetGovernor,
    BudgetLimits,
    BudgetSnapshot,
    DeadlineExceeded,
    KillSwitch,
    KillSwitchEngaged,
    Reservation,
    Resource,
    load_profiles,
    profile_limits,
)
from meridian.core.clock import Clock, FixedClock, SystemClock
from meridian.core.envfile import load_dotenv
from meridian.core.errors import ConfigError, DecisionError, MeridianError, PolicyError
from meridian.core.ids import uuid7, uuid7_timestamp_ms

__all__ = [
    "load_dotenv",
    "PROFILES",
    "BudgetError",
    "BudgetExceeded",
    "BudgetGovernor",
    "BudgetLimits",
    "BudgetSnapshot",
    "DeadlineExceeded",
    "KillSwitch",
    "KillSwitchEngaged",
    "Reservation",
    "Resource",
    "load_profiles",
    "profile_limits",
    "Clock",
    "ConfigError",
    "DecisionError",
    "FixedClock",
    "MeridianError",
    "PolicyError",
    "SystemClock",
    "uuid7",
    "uuid7_timestamp_ms",
]
