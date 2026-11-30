import asyncio
import random
from datetime import UTC, datetime

import pytest
from pydantic import BaseModel, ValidationError

from meridian.agents import AgentContext, AgentOutput, BaseAgent
from meridian.agents.a03_claim_extractor import PROMPTS_DIR
from meridian.core import (
    BudgetExceeded,
    BudgetGovernor,
    BudgetLimits,
    DeadlineExceeded,
    FixedClock,
    KillSwitchEngaged,
    Resource,
    uuid7,
)
from meridian.models import FakeAdapter, ModelRef, ModelRouter, RoleRoute, RouterError
from meridian.prompting import PromptRegistry
from meridian.schemas import AgentTask, BudgetSlice, FailureCode, Usage

NOW = datetime(2026, 11, 10, 12, 0, tzinfo=UTC)


class In(BaseModel):
    value: int


class Out(BaseModel):
    doubled: int


class Behaviour:
    """Configurable test agent: raises the given exception or returns a result."""

    def __init__(self, raises: BaseException | None = None) -> None:
        self.raises = raises


class DemoAgent(BaseAgent[In, Out]):
    agent_id = "A99"
    agent_version = "0.0.1"

    def __init__(self, behaviour: Behaviour) -> None:
        self._behaviour = behaviour

    async def run(self, inp: In, ctx: AgentContext) -> AgentOutput[Out]:
        if self._behaviour.raises is not None:
            raise self._behaviour.raises
        return AgentOutput(
            output=Out(doubled=inp.value * 2),
            usage=Usage(llm_calls=1),
            summary="doubled",
            warnings=["w" * 900],
            status="partial",
            output_refs={"ids": [uuid7()]},
        )


def make_ctx() -> AgentContext:
    clock = FixedClock(NOW)
    router = ModelRouter(
        {"p": FakeAdapter([])},
        {"r": RoleRoute("r", (ModelRef("p", "m", "fam"),))},
        clock=clock,
        rng=random.Random(0),
    )
    return AgentContext(
        router=router,
        prompts=PromptRegistry(PROMPTS_DIR),
        governor=BudgetGovernor(BudgetLimits(5, 1000, 5, 2, 60), clock=clock),
        clock=clock,
    )


def make_task(agent_id: str = "A99") -> AgentTask:
    return AgentTask(
        task_id=uuid7(),
        investigation_id=uuid7(),
        agent_id=agent_id,
        agent_version="0.0.1",
        prompt_version="demo@1",
        objective="test",
        budget=BudgetSlice(
            max_llm_calls=1, max_tokens=100, max_tool_calls=0, deadline=NOW, max_depth=1
        ),
        idempotency_key="k",
        created_at=NOW,
    )


def run(agent: DemoAgent, inp: In | None = None):  # type: ignore[no-untyped-def]
    return asyncio.run(agent.execute(make_task(), inp or In(value=21), make_ctx()))


def test_success_maps_to_agent_result_and_clips_long_warnings() -> None:
    outcome = run(DemoAgent(Behaviour()))
    assert outcome.output == Out(doubled=42)
    result = outcome.result
    assert result.status == "partial" and result.error is None
    assert result.summary == "doubled"
    assert len(result.warnings[0]) == 500 and result.warnings[0].endswith("...")
    assert result.usage.llm_calls == 1 and len(result.output_refs["ids"]) == 1


@pytest.mark.parametrize(
    ("exc", "code", "retryable"),
    [
        (BudgetExceeded(Resource.LLM_CALLS, 1, 0, "inv"), FailureCode.BUDGET_EXHAUSTED, False),
        (DeadlineExceeded("inv"), FailureCode.TIMEOUT, False),
        (KillSwitchEngaged("stop"), FailureCode.POLICY_BLOCKED, False),
        (
            RouterError(FailureCode.PROVIDER_DOWN, "all down", retryable=True),
            FailureCode.PROVIDER_DOWN,
            True,
        ),
        (RouterError(FailureCode.SCHEMA_INVALID, "bad"), FailureCode.SCHEMA_INVALID, False),
    ],
)
def test_known_failures_become_structured_results(
    exc: BaseException, code: FailureCode, retryable: bool
) -> None:
    outcome = run(DemoAgent(Behaviour(raises=exc)))
    assert outcome.output is None
    assert outcome.result.status == "failed"
    assert outcome.result.error is not None
    assert outcome.result.error.code is code
    assert outcome.result.error.retryable is retryable
    assert outcome.result.error.occurred_at == NOW


def test_validation_error_maps_to_schema_invalid() -> None:
    try:
        In.model_validate({"value": "x"})
    except ValidationError as exc:
        outcome = run(DemoAgent(Behaviour(raises=exc)))
    assert outcome.result.error is not None
    assert outcome.result.error.code is FailureCode.SCHEMA_INVALID


def test_unexpected_exception_is_internal_and_does_not_leak_details() -> None:
    outcome = run(DemoAgent(Behaviour(raises=RuntimeError("password=hunter2"))))
    error = outcome.result.error
    assert error is not None and error.code is FailureCode.INTERNAL
    assert "hunter2" not in error.message and "RuntimeError" in error.message
    assert error.retryable is False


def test_agent_id_mismatch_is_a_programming_error() -> None:
    agent = DemoAgent(Behaviour())
    with pytest.raises(ValueError):
        asyncio.run(agent.execute(make_task("A03"), In(value=1), make_ctx()))
