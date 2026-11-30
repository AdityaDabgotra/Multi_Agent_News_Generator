"""Scripted adapter for tests: no network, fully deterministic."""

from __future__ import annotations

from collections.abc import Callable, Sequence

from meridian.models.types import CompletionRequest, RawCompletion

FakeStep = str | BaseException | Callable[[CompletionRequest], "str | BaseException"]


class FakeAdapter:
    """Plays back a script. Each call consumes one step: text (success), an exception (raised),
    or a callable that inspects the request and returns text or an exception."""

    def __init__(self, script: Sequence[FakeStep], *, default_model_id: str = "fake-1") -> None:
        self._script = list(script)
        self._default_model_id = default_model_id
        self.calls: list[CompletionRequest] = []

    @property
    def remaining(self) -> int:
        return len(self._script)

    async def complete(self, request: CompletionRequest) -> RawCompletion:
        self.calls.append(request)
        if not self._script:
            raise RuntimeError("FakeAdapter script exhausted (the test made an unexpected call)")
        step = self._script.pop(0)
        outcome = step(request) if callable(step) else step
        if isinstance(outcome, BaseException):
            raise outcome
        prompt_chars = sum(len(m.content) for m in request.messages)
        return RawCompletion(
            text=outcome,
            tokens_in=max(1, prompt_chars // 4),
            tokens_out=max(1, len(outcome) // 4),
            model_id=request.model_id or self._default_model_id,
            latency_ms=5,
        )
