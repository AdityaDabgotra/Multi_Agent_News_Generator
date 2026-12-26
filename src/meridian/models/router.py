"""Model router (blueprint 8.2, service S10).

``ModelRouter.complete(role, messages, schema, governor)`` returns a *validated Pydantic object*
or raises ``RouterError``. It provides, in order of use:

  1. role -> ordered fallback chain of models (with optional "different family" exclusion, so a
     judge is never the same model family as the writer it judges),
  2. per-model circuit breakers (open models are skipped),
  3. retry with exponential backoff and jitter for retryable provider errors only,
  4. structured-output validation with a bounded *repair loop* (the validation errors are fed back
     to the model; at most ``max_repairs`` times per model),
  5. fail-over to the next model when retries or repairs are exhausted,
  6. Budget Governor accounting: every call reserves budget first and commits actual usage.

Budget stops (BudgetExceeded, DeadlineExceeded, KillSwitchEngaged) are never retried or failed
over: they propagate immediately so the orchestrator can terminate gracefully.
"""

from __future__ import annotations

import asyncio
import random
from collections.abc import Awaitable, Callable, Mapping, Sequence
from dataclasses import dataclass, field
from typing import Generic, TypeVar

from pydantic import BaseModel, ValidationError

from meridian.core.budget import BudgetGovernor, Resource
from meridian.core.clock import Clock, SystemClock
from meridian.models.adapters.base import ModelAdapter
from meridian.models.circuit import CircuitBreaker, CircuitState
from meridian.models.errors import OutputParseError, ProviderError, RouterError
from meridian.models.json_output import describe_validation_errors, parse_structured
from meridian.models.retry import RetryPolicy, backoff_delay
from meridian.models.types import CompletionRequest, Message, ModelRef, RoleRoute
from meridian.schemas.agents import FailureCode
from meridian.schemas.common import Usage

T = TypeVar("T", bound=BaseModel)
_LAST_OUTPUT_LIMIT = 400
Sleeper = Callable[[float], Awaitable[None]]


def estimate_tokens(messages: Sequence[Message], max_tokens: int) -> int:
    """Conservative pre-call estimate: ~4 characters per prompt token plus the output cap."""
    return sum(len(m.content) for m in messages) // 4 + max_tokens


def repair_prompt(problems: str) -> str:
    return (
        "Your previous reply could not be used because it did not match the required format:\n"
        f"{problems}\n"
        "Reply again with ONLY the corrected JSON that matches the required schema. "
        "No explanations, no code fences."
    )


@dataclass(frozen=True, slots=True)
class RouterResult(Generic[T]):
    value: T
    usage: Usage
    model: ModelRef
    llm_calls: int
    repairs: int
    failovers: int
    skipped_models: tuple[str, ...]


@dataclass
class _Stats:
    llm_calls: int = 0
    tokens_in: int = 0
    tokens_out: int = 0
    latency_ms: int = 0
    repairs: int = 0
    failovers: int = 0
    model_ids: list[str] = field(default_factory=list)
    skipped: list[str] = field(default_factory=list)

    def usage(self) -> Usage:
        return Usage(
            llm_calls=self.llm_calls,
            tokens_in=self.tokens_in,
            tokens_out=self.tokens_out,
            latency_ms=self.latency_ms,
            model_ids=list(dict.fromkeys(self.model_ids)),
        )


class _ModelFailed(Exception):
    """Internal: this model is done (retries or repairs exhausted); try the next one."""

    def __init__(
        self, code: FailureCode, message: str, retryable: bool, last_output: str | None = None
    ) -> None:
        super().__init__(message)
        self.code = code
        self.retryable = retryable
        self.last_output = last_output


class ModelRouter:
    def __init__(
        self,
        adapters: Mapping[str, ModelAdapter],
        routes: Mapping[str, RoleRoute],
        *,
        clock: Clock | None = None,
        retry: RetryPolicy | None = None,
        max_repairs: int = 2,
        sleep: Sleeper | None = None,
        rng: random.Random | None = None,
        breaker_factory: Callable[[], CircuitBreaker] | None = None,
    ) -> None:
        if max_repairs < 0:
            raise ValueError("max_repairs must be >= 0")
        self._adapters = dict(adapters)
        self._routes = dict(routes)
        self._clock = clock or SystemClock()
        self._retry = retry or RetryPolicy()
        self._max_repairs = max_repairs
        self._sleep: Sleeper = sleep or asyncio.sleep
        self._rng = rng or random.Random()
        self._breaker_factory = breaker_factory or (lambda: CircuitBreaker(clock=self._clock))
        self._breakers: dict[str, CircuitBreaker] = {}

    # ---- introspection (used by health monitoring later) -----------------------------------
    def breaker_state(self, model: ModelRef) -> CircuitState:
        return self._breaker(model).state

    def has_role(self, role: str) -> bool:
        return role in self._routes

    def _breaker(self, model: ModelRef) -> CircuitBreaker:
        if model.key not in self._breakers:
            self._breakers[model.key] = self._breaker_factory()
        return self._breakers[model.key]

    # ---- main entry point ---------------------------------------------------------------------
    async def complete(
        self,
        role: str,
        messages: Sequence[Message],
        schema: type[T],
        governor: BudgetGovernor,
        *,
        max_tokens: int = 1024,
        temperature: float = 0.0,
        exclude_family: str | None = None,
        timeout_s: float | None = None,
        retry: RetryPolicy | None = None,
        max_repairs: int | None = None,
    ) -> RouterResult[T]:
        route = self._routes.get(role)
        if route is None:
            raise RouterError(FailureCode.INTERNAL, f"no route configured for role '{role}'")
        candidates = [m for m in route.chain if m.family != exclude_family]
        if not candidates:
            raise RouterError(
                FailureCode.POLICY_BLOCKED,
                f"no eligible model for role '{role}' after excluding family '{exclude_family}'",
            )

        stats = _Stats()
        last: _ModelFailed | None = None
        json_schema = schema.model_json_schema()
        for model in candidates:
            adapter = self._adapters.get(model.provider)
            if adapter is None:
                raise RouterError(FailureCode.INTERNAL, f"no adapter registered: {model.provider}")
            breaker = self._breaker(model)
            if not breaker.allow():
                stats.skipped.append(model.key)
                continue
            try:
                value = await self._run_model(
                    model,
                    adapter,
                    breaker,
                    list(messages),
                    schema,
                    governor,
                    stats,
                    max_tokens=max_tokens,
                    temperature=temperature,
                    json_schema=json_schema,
                    timeout_s=timeout_s,
                    retry_policy=retry or self._retry,
                    repair_limit=self._max_repairs if max_repairs is None else max_repairs,
                )
            except _ModelFailed as failure:
                last = failure
                stats.failovers += 1
                continue
            return RouterResult(
                value=value,
                usage=stats.usage(),
                model=model,
                llm_calls=stats.llm_calls,
                repairs=stats.repairs,
                failovers=stats.failovers,
                skipped_models=tuple(stats.skipped),
            )

        if last is None:
            raise RouterError(
                FailureCode.PROVIDER_DOWN,
                f"all models for role '{role}' are unavailable (circuit open): {stats.skipped}",
                retryable=True,
            )
        raise RouterError(
            last.code,
            f"all models failed for role '{role}': {last}",
            retryable=last.retryable,
            last_output=last.last_output,
        )

    # ---- one model: retries and repairs ------------------------------------------------------
    async def _run_model(
        self,
        model: ModelRef,
        adapter: ModelAdapter,
        breaker: CircuitBreaker,
        messages: list[Message],
        schema: type[T],
        governor: BudgetGovernor,
        stats: _Stats,
        *,
        max_tokens: int,
        temperature: float,
        json_schema: dict[str, object],
        timeout_s: float | None,
        retry_policy: RetryPolicy,
        repair_limit: int,
    ) -> T:
        provider_failures = 0
        repairs = 0
        while True:
            calls_hold = governor.reserve(Resource.LLM_CALLS, 1)
            try:
                tokens_hold = governor.reserve(
                    Resource.TOKENS, estimate_tokens(messages, max_tokens)
                )
            except BaseException:
                calls_hold.release()
                raise
            request = CompletionRequest(
                messages=tuple(messages),
                model_id=model.model_id,
                max_tokens=max_tokens,
                temperature=temperature,
                json_schema=json_schema,
                timeout_s=timeout_s,
            )
            try:
                raw = await adapter.complete(request)
            except ProviderError as exc:
                calls_hold.commit(1)  # the call was made, so it counts
                tokens_hold.release()
                stats.llm_calls += 1
                if exc.counts_against_breaker:
                    breaker.record_failure()
                provider_failures += 1
                can_retry = (
                    exc.retryable
                    and provider_failures < retry_policy.max_attempts
                    and breaker.state is not CircuitState.OPEN
                )
                if not can_retry:
                    raise _ModelFailed(exc.code, f"{model.key}: {exc}", exc.retryable) from exc
                await self._sleep(
                    backoff_delay(
                        provider_failures, retry_policy, self._rng, retry_after_s=exc.retry_after_s
                    )
                )
                continue
            except BaseException:
                calls_hold.release()
                tokens_hold.release()
                raise

            calls_hold.commit(1)
            tokens_hold.commit(raw.tokens_in + raw.tokens_out)
            breaker.record_success()
            stats.llm_calls += 1
            stats.tokens_in += raw.tokens_in
            stats.tokens_out += raw.tokens_out
            stats.latency_ms += raw.latency_ms
            stats.model_ids.append(raw.model_id)

            try:
                return parse_structured(raw.text, schema)
            except (OutputParseError, ValidationError) as exc:
                if repairs >= repair_limit:
                    raise _ModelFailed(
                        FailureCode.SCHEMA_INVALID,
                        f"{model.key}: output invalid after {repairs} repair attempts",
                        False,
                        last_output=raw.text[:_LAST_OUTPUT_LIMIT],
                    ) from exc
                repairs += 1
                stats.repairs += 1
                messages.append(Message("assistant", raw.text))
                messages.append(Message("user", repair_prompt(describe_validation_errors(exc))))
