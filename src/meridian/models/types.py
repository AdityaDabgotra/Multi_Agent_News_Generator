"""Plain data types shared by the router and its adapters."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Literal


@dataclass(frozen=True, slots=True)
class Message:
    role: Literal["system", "user", "assistant"]
    content: str


@dataclass(frozen=True, slots=True)
class CompletionRequest:
    messages: tuple[Message, ...]
    model_id: str
    max_tokens: int = 1024
    temperature: float = 0.0
    json_schema: dict[str, Any] | None = None
    timeout_s: float | None = None  # None: the adapter's own configured timeout applies


@dataclass(frozen=True, slots=True)
class RawCompletion:
    text: str
    tokens_in: int
    tokens_out: int
    model_id: str
    latency_ms: int = 0


@dataclass(frozen=True, slots=True)
class ModelRef:
    """One concrete model: ``provider`` is the adapter key, ``family`` drives judge independence."""

    provider: str
    model_id: str
    family: str

    @property
    def key(self) -> str:
        return f"{self.provider}:{self.model_id}"


@dataclass(frozen=True, slots=True)
class RoleRoute:
    """Ordered fallback chain for one role (first entry is the primary)."""

    role: str
    chain: tuple[ModelRef, ...]

    def __post_init__(self) -> None:
        if not self.chain:
            raise ValueError("a route needs at least one model")
