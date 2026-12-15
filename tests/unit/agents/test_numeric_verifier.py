"""Unit tests for A08 Numeric and Statistical Verifier. SYNTHETIC data."""

from __future__ import annotations

import asyncio
import json
import random
from datetime import UTC, datetime
from pathlib import Path

import pytest

from meridian.agents import AgentContext
from meridian.agents.a08_numeric import (
    PROMPTS_DIR,
    NumericCheckInput,
    NumericSpec,
    NumericVerifierAgent,
    RequiredDatum,
    SandboxError,
    default_tolerance_policy,
    evaluate_formula,
    evaluate_numeric_spec,
    load_tolerance_policy,
    verify_numeric_deterministically,
    within_tolerance,
)
from meridian.core import BudgetGovernor, BudgetLimits, FixedClock, PolicyError, uuid7
from meridian.models import FakeAdapter, ModelRef, ModelRouter, ProviderUnavailable, RoleRoute
from meridian.prompting import PromptRegistry
from meridian.schemas import (
    AgentTask,
    BudgetSlice,
    Claim,
    ClaimType,
    ConfidenceMeta,
    Directness,
    Evidence,
    Impact,
    SourceType,
    Stance,
)

NOW = datetime(2026, 12, 15, 12, 0, tzinfo=UTC)
POLICY_PATH = Path(__file__).parents[3] / "config" / "tolerance_policy.yaml"


def make_claim(text: str = "GDP rose by 4.5 percent in 2025.") -> Claim:
    return Claim(
        claim_id=uuid7(),
        article_id=uuid7(),
        text=text,
        original_span=(0, min(len(text), 40)),
        claim_type=ClaimType.STATISTIC,
        check_worthiness=0.9,
        verifiable=True,
        impact=Impact.MEDIUM,
    )


def make_ev(excerpt: str, stance: Stance = Stance.SUPPORTS) -> Evidence:
    return Evidence(
        evidence_id=uuid7(),
        claim_ids=[uuid7()],
        source_id=uuid7(),
        article_id=None,
        url="https://stats.gov/release",
        publisher="stats.gov",
        author=None,
        published_at=NOW,
        retrieved_at=NOW,
        snapshot_ref="sha256:abc",
        snapshot_sha256="a" * 64,
        excerpt=excerpt,
        excerpt_char_start=0,
        excerpt_char_end=len(excerpt),
        evidence_type=SourceType.PRIMARY_OFFICIAL,
        directness=Directness.PRIMARY,
        stance=stance,
        stance_confidence=ConfidenceMeta(kind="rule_derived"),
        origin_group_id=uuid7(),
        credibility_profile_id=None,
        extraction_method="llm_quarantined",
        verification_status="quote_verified",
    )


def make_ctx(replies: list[object]) -> AgentContext:
    clock = FixedClock(NOW)
    router = ModelRouter(
        {"p": FakeAdapter(replies)},
        {"numeric_spec": RoleRoute("numeric_spec", (ModelRef("p", "m", "fam"),))},
        clock=clock,
        rng=random.Random(0),
    )
    return AgentContext(
        router=router,
        prompts=PromptRegistry(PROMPTS_DIR),
        governor=BudgetGovernor(BudgetLimits(10, 30_000, 10, 2, 120), clock=clock),
        clock=clock,
    )


def make_task() -> AgentTask:
    return AgentTask(
        task_id=uuid7(),
        investigation_id=uuid7(),
        agent_id="A08",
        agent_version="0.1.0",
        prompt_version="numeric_spec@1",
        objective="verify numeric claim",
        budget=BudgetSlice(
            max_llm_calls=5, max_tokens=10_000, max_tool_calls=0, deadline=NOW, max_depth=1
        ),
        idempotency_key=f"num-{uuid7()}",
        created_at=NOW,
    )


def test_tolerance_policy_matches_code_defaults_and_rejects_bad_files(tmp_path: Path) -> None:
    assert load_tolerance_policy(POLICY_PATH) == default_tolerance_policy()
    with pytest.raises(PolicyError):
        load_tolerance_policy(tmp_path / "missing.yaml")
    bad = tmp_path / "bad.yaml"
    bad.write_text("- not a mapping\n", encoding="utf-8")
    with pytest.raises(PolicyError):
        load_tolerance_policy(bad)


def test_sandbox_evaluates_arithmetic_and_blocks_unsafe_syntax() -> None:
    assert evaluate_formula(
        "(new - old) / old * 100", {"new": 105.0, "old": 100.0}
    ) == pytest.approx(5.0)
    assert evaluate_formula("round(sum([a, b]) / 2, 1)", {"a": 3.0, "b": 4.2}) == pytest.approx(3.6)

    for expr in (
        "__import__('os').system('echo x')",
        "a.__class__",
        "1 / 0",
        "missing_var + 1",
        "2 ** 500",
        "True + 1",
        "open('x')",
        "",
    ):
        with pytest.raises(SandboxError):
            evaluate_formula(expr, {"a": 1.0})


def test_within_tolerance_bands() -> None:
    assert within_tolerance(4.5, 4.5, "exact")
    assert not within_tolerance(4.5, 4.51, "exact")
    assert within_tolerance(100.4, 100.0, "rounded")
    assert within_tolerance(104.0, 100.0, "approximate")
    assert not within_tolerance(115.0, 100.0, "approximate")


def test_evaluate_numeric_spec_detects_unit_and_denominator_issues() -> None:
    claim = make_claim("Rates rose by 2.5 percentage points.")
    ev_bp = make_ev("The committee raised rates by 25 basis points.")
    spec = NumericSpec(
        quantity="rate hike",
        value=2.5,
        unit="percentage points",
        required_data=[RequiredDatum(measure="hike")],
        formula="hike",
        tolerance_class="exact",
    )
    unit_res = evaluate_numeric_spec(claim, spec, {"hike": 2.5}, [ev_bp])
    assert unit_res.outcome == "unit_issue" and unit_res.unit_issue is True

    pc_claim = make_claim("Crime rose to 50 per capita.")
    ev_total = make_ev("Total incidents rose to 50 in the district.")
    pc_spec = NumericSpec(
        quantity="crime rate",
        value=50.0,
        unit="incidents",
        required_data=[RequiredDatum(measure="incidents")],
        formula="incidents",
    )
    denom_res = evaluate_numeric_spec(pc_claim, pc_spec, {"incidents": 50.0}, [ev_total])
    assert denom_res.outcome == "denominator_issue" and denom_res.denominator_issue is True


def test_agent_llm_path_and_deterministic_fallback() -> None:
    claim = make_claim("Inflation rose by 5 percent.")
    ev = make_ev("Prices rose from 100 to 105, an increase of 5 percent.")
    reply = {
        "quantity": "inflation change",
        "value": 5.0,
        "unit": "percent",
        "required_data": [{"measure": "old"}, {"measure": "new"}],
        "formula": "(new - old) / old * 100",
        "tolerance_class": "rounded",
    }
    ctx = make_ctx([json.dumps(reply)])
    outcome = asyncio.run(
        NumericVerifierAgent().execute(
            make_task(),
            NumericCheckInput(claim=claim, evidence=[ev], values={"old": 100.0, "new": 105.0}),
            ctx,
        )
    )
    assert outcome.result.status == "ok" and outcome.output is not None
    assert outcome.output.result.outcome == "match"
    assert outcome.output.result.computed_value == pytest.approx(5.0)
    assert outcome.output.result.spec_source == "llm"

    down_ctx = make_ctx([ProviderUnavailable("down")] * 5)
    fallback = asyncio.run(
        NumericVerifierAgent().execute(
            make_task(),
            NumericCheckInput(claim=claim, evidence=[ev]),
            down_ctx,
        )
    )
    assert fallback.result.status == "ok" and fallback.output is not None
    assert fallback.output.result.outcome == "match"
    assert fallback.output.result.spec_source == "deterministic"


def test_deterministic_numeric_check_never_guesses_without_evidence() -> None:
    claim = make_claim("Output increased by 12 percent.")
    assert verify_numeric_deterministically(claim, []).outcome == "unverifiable"
    refute_only = [make_ev("Output actually fell by 3 percent.", stance=Stance.REFUTES)]
    assert verify_numeric_deterministically(claim, refute_only).outcome == "mismatch"
