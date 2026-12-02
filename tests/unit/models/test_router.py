import asyncio
import random
from datetime import UTC, datetime, timedelta

import pytest
from pydantic import BaseModel

from meridian.core import (
    BudgetExceeded,
    BudgetGovernor,
    BudgetLimits,
    FixedClock,
    KillSwitch,
    KillSwitchEngaged,
    Resource,
)
from meridian.models import (
    CircuitBreaker,
    CircuitState,
    FakeAdapter,
    Message,
    ModelAdapter,
    ModelRef,
    ModelRouter,
    ProviderBadRequest,
    ProviderRateLimited,
    ProviderTimeout,
    ProviderUnavailable,
    RetryPolicy,
    RoleRoute,
    RouterError,
)
from meridian.schemas import FailureCode

START = datetime(2026, 11, 10, 12, 0, tzinfo=UTC)
GOOD = '{"answer": "ok", "score": 1}'
BAD = "this is not json"
MESSAGES = [Message("system", "be brief"), Message("user", "question?")]

A = ModelRef("pa", "model-a", "family-x")
B = ModelRef("pb", "model-b", "family-y")


class Answer(BaseModel):
    answer: str
    score: int


class Harness:
    def __init__(
        self,
        adapters: dict[str, ModelAdapter],
        chain: list[ModelRef],
        *,
        retry: RetryPolicy | None = None,
        max_repairs: int = 2,
        breaker_threshold: int = 5,
        limits: BudgetLimits | None = None,
        kill_switch: KillSwitch | None = None,
    ) -> None:
        self.clock = FixedClock(START)
        self.sleeps: list[float] = []

        async def fake_sleep(seconds: float) -> None:
            self.sleeps.append(seconds)

        self.router = ModelRouter(
            adapters,
            {"r": RoleRoute("r", tuple(chain))},
            clock=self.clock,
            retry=retry or RetryPolicy(max_attempts=3, base_delay_s=2.0, jitter_s=1.0),
            max_repairs=max_repairs,
            sleep=fake_sleep,
            rng=random.Random(0),
            breaker_factory=lambda: CircuitBreaker(
                failure_threshold=breaker_threshold, recovery_s=30, clock=self.clock
            ),
        )
        self.governor = BudgetGovernor(
            limits or BudgetLimits(20, 1_000_000, 5, 2, 600),
            clock=self.clock,
            kill_switch=kill_switch,
        )

    def complete(self, **kwargs: object):  # type: ignore[no-untyped-def]
        return asyncio.run(
            self.router.complete("r", MESSAGES, Answer, self.governor, **kwargs)  # type: ignore[arg-type]
        )


def test_success_returns_validated_object_and_accounts_usage() -> None:
    adapter = FakeAdapter([GOOD])
    h = Harness({"pa": adapter}, [A])
    result = h.complete()
    assert result.value == Answer(answer="ok", score=1)
    assert result.model == A
    assert (result.llm_calls, result.repairs, result.failovers) == (1, 0, 0)
    assert result.usage.llm_calls == 1 and result.usage.model_ids == ["model-a"]
    snap = h.governor.snapshot()
    assert snap.used[Resource.LLM_CALLS] == 1
    assert snap.used[Resource.TOKENS] == result.usage.tokens_in + result.usage.tokens_out
    assert snap.reserved[Resource.LLM_CALLS] == 0 and snap.reserved[Resource.TOKENS] == 0


def test_request_carries_json_schema_and_model_id() -> None:
    adapter = FakeAdapter([GOOD])
    Harness({"pa": adapter}, [A]).complete(max_tokens=200)
    request = adapter.calls[0]
    assert request.model_id == "model-a" and request.max_tokens == 200
    assert request.json_schema == Answer.model_json_schema()
    assert [m.role for m in request.messages] == ["system", "user"]


def test_repair_loop_feeds_errors_back_and_succeeds() -> None:
    adapter = FakeAdapter([BAD, '{"answer": "x", "score": "many"}', GOOD])
    h = Harness({"pa": adapter}, [A])
    result = h.complete()
    assert result.value.answer == "ok"
    assert (result.llm_calls, result.repairs) == (3, 2)
    second_request = adapter.calls[1].messages
    assert second_request[-2] == Message("assistant", BAD)
    assert (
        second_request[-1].role == "user"
        and "ONLY the corrected JSON" in second_request[-1].content
    )
    third_request = adapter.calls[2].messages
    assert "score" in third_request[-1].content  # validation problem was described


def test_repairs_exhausted_fails_over_to_next_model() -> None:
    a, b = FakeAdapter([BAD, BAD, BAD]), FakeAdapter([GOOD])
    h = Harness({"pa": a, "pb": b}, [A, B])
    result = h.complete()
    assert result.model == B
    assert result.failovers == 1 and result.repairs == 2
    assert result.llm_calls == 4  # 1 + 2 repairs on A, then 1 on B
    assert len(a.calls) == 3


def test_repairs_exhausted_without_fallback_raises_schema_invalid() -> None:
    h = Harness({"pa": FakeAdapter([BAD, BAD, BAD])}, [A])
    with pytest.raises(RouterError) as info:
        h.complete()
    assert info.value.code is FailureCode.SCHEMA_INVALID
    assert info.value.retryable is False


def test_zero_repairs_configured() -> None:
    adapter = FakeAdapter([BAD])
    h = Harness({"pa": adapter}, [A], max_repairs=0)
    with pytest.raises(RouterError):
        h.complete()
    assert len(adapter.calls) == 1


def test_retryable_error_is_retried_with_backoff() -> None:
    adapter = FakeAdapter([ProviderUnavailable("blip"), GOOD])
    h = Harness({"pa": adapter}, [A])
    result = h.complete()
    assert result.value.answer == "ok" and result.llm_calls == 2
    assert len(h.sleeps) == 1 and 2.0 <= h.sleeps[0] <= 3.0


def test_backoff_grows_between_attempts() -> None:
    adapter = FakeAdapter([ProviderTimeout("t1"), ProviderTimeout("t2"), GOOD])
    h = Harness({"pa": adapter}, [A])
    h.complete()
    assert len(h.sleeps) == 2
    assert 2.0 <= h.sleeps[0] <= 3.0 and 4.0 <= h.sleeps[1] <= 5.0


def test_retry_after_is_respected() -> None:
    adapter = FakeAdapter([ProviderRateLimited("slow down", retry_after_s=9.0), GOOD])
    h = Harness({"pa": adapter}, [A])
    h.complete()
    assert h.sleeps[0] >= 9.0


def test_retries_exhausted_fails_over() -> None:
    a = FakeAdapter([ProviderUnavailable("1"), ProviderUnavailable("2"), ProviderUnavailable("3")])
    b = FakeAdapter([GOOD])
    h = Harness({"pa": a, "pb": b}, [A, B])
    result = h.complete()
    assert result.model == B and result.failovers == 1
    assert len(a.calls) == 3 and len(h.sleeps) == 2


def test_non_retryable_error_is_not_retried_and_does_not_trip_breaker() -> None:
    a = FakeAdapter([ProviderBadRequest("rejected")])
    b = FakeAdapter([GOOD])
    h = Harness({"pa": a, "pb": b}, [A, B], breaker_threshold=1)
    result = h.complete()
    assert result.model == B and h.sleeps == []
    assert h.router.breaker_state(A) is CircuitState.CLOSED


def test_all_models_fail_reports_last_failure_code() -> None:
    a = FakeAdapter([ProviderUnavailable("x")] * 3)
    b = FakeAdapter([ProviderTimeout("y")] * 3)
    h = Harness({"pa": a, "pb": b}, [A, B])
    with pytest.raises(RouterError) as info:
        h.complete()
    assert info.value.code is FailureCode.TIMEOUT
    assert info.value.retryable is True


def test_open_circuit_skips_model_then_recovers() -> None:
    a = FakeAdapter([ProviderUnavailable("1"), ProviderUnavailable("2"), GOOD])
    b = FakeAdapter([GOOD, GOOD])
    h = Harness(
        {"pa": a, "pb": b},
        [A, B],
        retry=RetryPolicy(max_attempts=1),
        breaker_threshold=2,
    )
    assert h.complete().model == B  # A fails once (1 of 2)
    assert h.complete().model == B  # A fails again -> circuit opens
    assert h.router.breaker_state(A) is CircuitState.OPEN
    # the third request must skip A entirely (A's script still has a GOOD it never reaches)
    b2 = FakeAdapter([GOOD])
    h.router._adapters["pb"] = b2  # noqa: SLF001 - swap adapter to prove A is not called
    result = h.complete()
    assert result.model == B and result.skipped_models == (A.key,)
    assert len(a.calls) == 2
    # after the recovery time, one probe goes to A and closes the circuit
    h.clock.advance(timedelta(seconds=31))
    assert h.complete().model == A
    assert h.router.breaker_state(A) is CircuitState.CLOSED


def test_all_circuits_open_raises_retryable_provider_down() -> None:
    a = FakeAdapter([ProviderUnavailable("1"), ProviderUnavailable("2")])
    h = Harness({"pa": a}, [A], retry=RetryPolicy(max_attempts=1), breaker_threshold=2)
    for _ in range(2):
        with pytest.raises(RouterError):
            h.complete()
    with pytest.raises(RouterError) as info:
        h.complete()
    assert info.value.code is FailureCode.PROVIDER_DOWN and info.value.retryable is True
    assert len(a.calls) == 2


def test_exclude_family_enforces_judge_independence() -> None:
    a, b = FakeAdapter([GOOD]), FakeAdapter([GOOD])
    h = Harness({"pa": a, "pb": b}, [A, B])
    result = h.complete(exclude_family="family-x")
    assert result.model == B and len(a.calls) == 0


def test_exclude_family_with_no_eligible_model_is_policy_blocked() -> None:
    h = Harness({"pa": FakeAdapter([GOOD])}, [A])
    with pytest.raises(RouterError) as info:
        h.complete(exclude_family="family-x")
    assert info.value.code is FailureCode.POLICY_BLOCKED


def test_unknown_role_and_missing_adapter_are_configuration_errors() -> None:
    h = Harness({"pa": FakeAdapter([GOOD])}, [A])
    with pytest.raises(RouterError) as info:
        asyncio.run(h.router.complete("nope", MESSAGES, Answer, h.governor))
    assert info.value.code is FailureCode.INTERNAL
    h2 = Harness({}, [A])
    with pytest.raises(RouterError) as info2:
        h2.complete()
    assert info2.value.code is FailureCode.INTERNAL


def test_budget_exceeded_propagates_without_calling_the_provider() -> None:
    adapter = FakeAdapter([GOOD])
    h = Harness({"pa": adapter}, [A], limits=BudgetLimits(0, 1000, 5, 2, 600))
    with pytest.raises(BudgetExceeded):
        h.complete()
    assert adapter.calls == []


def test_token_budget_failure_releases_the_call_reservation() -> None:
    adapter = FakeAdapter([GOOD])
    h = Harness({"pa": adapter}, [A], limits=BudgetLimits(5, 100, 5, 2, 600))
    with pytest.raises(BudgetExceeded):
        h.complete(max_tokens=4096)  # estimate far exceeds 100 tokens
    snap = h.governor.snapshot()
    assert snap.reserved[Resource.LLM_CALLS] == 0 and snap.used[Resource.LLM_CALLS] == 0
    assert adapter.calls == []


def test_kill_switch_propagates() -> None:
    switch = KillSwitch()
    switch.engage("stop")
    h = Harness({"pa": FakeAdapter([GOOD])}, [A], kill_switch=switch)
    with pytest.raises(KillSwitchEngaged):
        h.complete()


def test_budget_limit_reached_mid_repair_propagates() -> None:
    adapter = FakeAdapter([BAD, BAD, GOOD])
    h = Harness({"pa": adapter}, [A], limits=BudgetLimits(2, 1_000_000, 5, 2, 600))
    with pytest.raises(BudgetExceeded):
        h.complete()
    assert len(adapter.calls) == 2


def test_failed_provider_call_counts_as_a_call_but_spends_no_tokens() -> None:
    adapter = FakeAdapter([ProviderUnavailable("x"), GOOD])
    h = Harness({"pa": adapter}, [A])
    result = h.complete()
    snap = h.governor.snapshot()
    assert snap.used[Resource.LLM_CALLS] == 2
    assert snap.used[Resource.TOKENS] == result.usage.tokens_in + result.usage.tokens_out
    assert snap.reserved[Resource.TOKENS] == 0


def test_unexpected_adapter_exception_releases_reservations() -> None:
    class Boom:
        async def complete(self, request):  # type: ignore[no-untyped-def]
            raise ValueError("bug in adapter")

    h = Harness({"pa": Boom()}, [A])
    with pytest.raises(ValueError):
        h.complete()
    snap = h.governor.snapshot()
    assert snap.reserved[Resource.LLM_CALLS] == 0 and snap.reserved[Resource.TOKENS] == 0
    assert snap.used[Resource.LLM_CALLS] == 0


def test_route_requires_a_model() -> None:
    with pytest.raises(ValueError):
        RoleRoute("r", ())


def test_invalid_max_repairs() -> None:
    with pytest.raises(ValueError):
        ModelRouter({}, {}, max_repairs=-1)


def test_schema_invalid_error_carries_the_last_raw_output_clipped() -> None:
    long_garbage = "x" * 1000
    h = Harness({"pa": FakeAdapter(["first bad", "second bad", long_garbage])}, [A])
    with pytest.raises(RouterError) as info:
        h.complete()
    assert info.value.code is FailureCode.SCHEMA_INVALID
    assert info.value.last_output == "x" * 400  # most recent reply, clipped


def test_empty_model_output_is_reported_as_empty_not_missing() -> None:
    h = Harness({"pa": FakeAdapter(["", "", ""])}, [A])
    with pytest.raises(RouterError) as info:
        h.complete()
    assert info.value.last_output == ""


def test_non_schema_failures_have_no_last_output() -> None:
    h = Harness({"pa": FakeAdapter([ProviderBadRequest("x")])}, [A])
    with pytest.raises(RouterError) as info:
        h.complete()
    assert info.value.last_output is None
