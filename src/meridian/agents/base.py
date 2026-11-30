"""Agent runtime contract (AGENT_SPECIFICATIONS section 1).

An agent turns a typed input into a typed output using the router, the prompt registry and the
Budget Governor from its ``AgentContext``. ``execute`` wraps ``run`` and converts every failure
into a structured ``AgentResult`` instead of an exception, so the orchestrator always receives a
terminal state it can act on.
"""

from __future__ import annotations

from abc import ABC, abstractmethod
from collections.abc import Callable
from dataclasses import dataclass, field
from typing import ClassVar, Generic, Literal, TypeVar
from uuid import UUID

from pydantic import BaseModel, ValidationError

from meridian.core import (
    BudgetExceeded,
    BudgetGovernor,
    Clock,
    DeadlineExceeded,
    KillSwitchEngaged,
    uuid7,
)
from meridian.models import ModelRouter, RouterError
from meridian.prompting import PromptRegistry
from meridian.schemas import AgentFailure, AgentResult, AgentTask, FailureCode, Usage

InT = TypeVar("InT", bound=BaseModel)
OutT = TypeVar("OutT", bound=BaseModel)

_MAX_TEXT = 500


@dataclass(frozen=True)
class AgentContext:
    router: ModelRouter
    prompts: PromptRegistry
    governor: BudgetGovernor
    clock: Clock
    new_id: Callable[[], UUID] = uuid7


@dataclass(frozen=True)
class AgentOutput(Generic[OutT]):
    output: OutT
    usage: Usage = field(default_factory=Usage)
    summary: str | None = None
    warnings: list[str] = field(default_factory=list)
    status: Literal["ok", "partial"] = "ok"
    output_refs: dict[str, list[UUID]] = field(default_factory=dict)


@dataclass(frozen=True)
class AgentOutcome(Generic[OutT]):
    result: AgentResult
    output: OutT | None


def _clip(text: str) -> str:
    return text if len(text) <= _MAX_TEXT else text[: _MAX_TEXT - 3] + "..."


class BaseAgent(ABC, Generic[InT, OutT]):
    agent_id: ClassVar[str]
    agent_version: ClassVar[str]
    quarantined: ClassVar[bool] = False  # True: reads untrusted text, must never have tools

    @abstractmethod
    async def run(self, inp: InT, ctx: AgentContext) -> AgentOutput[OutT]:
        """Do the work. May raise; ``execute`` converts exceptions to a failed AgentResult."""

    async def execute(self, task: AgentTask, inp: InT, ctx: AgentContext) -> AgentOutcome[OutT]:
        if task.agent_id != self.agent_id:
            raise ValueError(f"task is for {task.agent_id}, this agent is {self.agent_id}")
        try:
            produced = await self.run(inp, ctx)
        except BudgetExceeded as exc:
            return self._failed(task, ctx, FailureCode.BUDGET_EXHAUSTED, exc, retryable=False)
        except DeadlineExceeded as exc:
            return self._failed(task, ctx, FailureCode.TIMEOUT, exc, retryable=False)
        except KillSwitchEngaged as exc:
            return self._failed(task, ctx, FailureCode.POLICY_BLOCKED, exc, retryable=False)
        except RouterError as exc:
            return self._failed(task, ctx, exc.code, exc, retryable=exc.retryable)
        except ValidationError as exc:
            return self._failed(task, ctx, FailureCode.SCHEMA_INVALID, exc, retryable=False)
        except Exception as exc:  # noqa: BLE001 - last resort; never leak internals
            failure = AgentFailure(
                code=FailureCode.INTERNAL,
                retryable=False,
                message=_clip(f"unexpected {type(exc).__name__}"),
                occurred_at=ctx.clock.now(),
            )
            return self._outcome_failed(task, failure)
        result = AgentResult(
            task_id=task.task_id,
            agent_id=self.agent_id,
            status=produced.status,
            output_refs=produced.output_refs,
            summary=_clip(produced.summary) if produced.summary else None,
            warnings=[_clip(w) for w in produced.warnings],
            usage=produced.usage,
        )
        return AgentOutcome(result, produced.output)

    def _failed(
        self,
        task: AgentTask,
        ctx: AgentContext,
        code: FailureCode,
        exc: Exception,
        *,
        retryable: bool,
    ) -> AgentOutcome[OutT]:
        failure = AgentFailure(
            code=code,
            retryable=retryable,
            message=_clip(str(exc) or type(exc).__name__),
            occurred_at=ctx.clock.now(),
        )
        return self._outcome_failed(task, failure)

    def _outcome_failed(self, task: AgentTask, failure: AgentFailure) -> AgentOutcome[OutT]:
        result = AgentResult(
            task_id=task.task_id, agent_id=self.agent_id, status="failed", error=failure
        )
        return AgentOutcome(result, None)
