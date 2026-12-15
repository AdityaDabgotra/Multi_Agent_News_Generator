"""A08 Numeric and Statistical Verifier (privileged: sees Claim & verified Evidence only)."""

from __future__ import annotations

import math
import re
from collections.abc import Mapping, Sequence
from typing import Literal

from pydantic import ValidationError

from meridian.agents.a08_numeric.sandbox import SandboxError, evaluate_formula
from meridian.agents.a08_numeric.schemas import (
    ComparisonBaseline,
    ComparisonSpec,
    NumericCheckInput,
    NumericCheckOutput,
    NumericCheckResult,
    NumericSpec,
    RawNumericSpec,
    ToleranceClass,
    TolerancePolicy,
    default_tolerance_policy,
)
from meridian.agents.base import AgentContext, AgentOutput, BaseAgent
from meridian.evidence.numbers import extract_numbers, strip_dates, ungrounded_numbers
from meridian.models import Message, RouterError
from meridian.prompting import data_text
from meridian.schemas import Claim, Evidence, Stance, Usage

NUMERIC_PROMPT = "numeric_spec"

_PERCENT_RE = re.compile(r"\bpercent(?:age)?\b|%", re.IGNORECASE)
_PP_RE = re.compile(r"\bpercentage points?\b", re.IGNORECASE)
_BP_RE = re.compile(r"\bbasis points?\b|\bbps\b", re.IGNORECASE)
_PER_CAPITA_RE = re.compile(r"\b(per capita|per person|per 100,?000|per 1,?000|rate)\b", re.I)


def within_tolerance(
    claimed: float,
    computed: float,
    tolerance_class: ToleranceClass,
    policy: TolerancePolicy | None = None,
) -> bool:
    """Compare claimed and computed values using the configured TolerancePolicy."""
    pol = policy or default_tolerance_policy()
    band = pol.band_for(tolerance_class)
    return math.isclose(claimed, computed, rel_tol=band.rel_tol, abs_tol=band.abs_tol)


def _unit_kind(text: str) -> str | None:
    if _BP_RE.search(text):
        return "basis_points"
    if _PP_RE.search(text):
        return "percentage_points"
    if _PERCENT_RE.search(text):
        return "percent"
    return None


def detect_unit_issue(
    claim_text: str,
    evidence: Sequence[Evidence],
    spec: NumericSpec | None = None,
    *,
    policy: TolerancePolicy | None = None,
) -> str | None:
    """Detect percent vs percentage-points vs basis-points mismatches between claim and evidence."""
    pol = policy or default_tolerance_policy()
    if not pol.percent_vs_percentage_points_strict:
        return None
    claim_unit = _unit_kind(spec.unit if spec and spec.unit else claim_text)
    if claim_unit is None:
        return None
    decisive = [e for e in evidence if e.stance in (Stance.SUPPORTS, Stance.REFUTES)]
    ev_units = {u for e in decisive if (u := _unit_kind(e.excerpt)) is not None}
    if ev_units and claim_unit not in ev_units:
        return f"claim uses {claim_unit} while verified evidence uses {sorted(ev_units)}"
    return None


def detect_denominator_issue(
    claim_text: str,
    evidence: Sequence[Evidence],
    spec: NumericSpec | None = None,
) -> str | None:
    """Flag per-capita/rate claims when decisive evidence lacks any matching denominator cue."""
    decisive = [e for e in evidence if e.stance in (Stance.SUPPORTS, Stance.REFUTES)]
    if not decisive:
        return None
    claim_match = _PER_CAPITA_RE.search(claim_text)
    needs_ratio = claim_match is not None or (
        spec is not None and spec.comparison is not None and spec.comparison.type == "ratio"
    )
    if not needs_ratio:
        return None
    if any(_PER_CAPITA_RE.search(e.excerpt) for e in decisive):
        return None
    if claim_match is not None:
        return f"claim uses {claim_match.group(1)!r} but decisive evidence has no rate/denominator"
    return None


def _normalize_spec(raw: RawNumericSpec) -> NumericSpec | None:
    if raw.value is None or not raw.formula.strip() or not raw.quantity.strip():
        return None
    comparison: ComparisonSpec | None = None
    if raw.comparison_type is not None:
        baseline = (
            ComparisonBaseline(value=raw.baseline_value, period=raw.baseline_period or "")
            if raw.baseline_value is not None
            else None
        )
        comparison = ComparisonSpec(type=raw.comparison_type, baseline=baseline)
    try:
        return NumericSpec(
            quantity=" ".join(raw.quantity.split())[:200],
            value=raw.value,
            unit=" ".join(raw.unit.split())[:80],
            period_from=raw.period_from,
            period_to=raw.period_to,
            geography=raw.geography,
            comparison=comparison,
            required_data=raw.required_data[:10],
            formula=raw.formula.strip()[:300],
            tolerance_class=raw.tolerance_class,
        )
    except ValidationError:
        return None


def evaluate_numeric_spec(
    claim: Claim,
    spec: NumericSpec,
    values: Mapping[str, float],
    evidence: Sequence[Evidence],
    *,
    policy: TolerancePolicy | None = None,
    spec_source: Literal["caller", "llm", "deterministic"] = "caller",
) -> NumericCheckResult:
    """Evaluate a structured NumericSpec inside the safe AST sandbox and check tolerances."""
    pol = policy or default_tolerance_policy()
    notes: list[str] = []
    unit_msg = detect_unit_issue(claim.text, evidence, spec, policy=pol)
    if unit_msg:
        notes.append(unit_msg)
        return NumericCheckResult(
            outcome="unit_issue",
            claimed_value=spec.value,
            unit=spec.unit,
            tolerance_class=spec.tolerance_class,
            unit_issue=True,
            spec_source=spec_source,
            notes=notes,
        )
    denom_msg = detect_denominator_issue(claim.text, evidence, spec)
    if denom_msg:
        notes.append(denom_msg)
        return NumericCheckResult(
            outcome="denominator_issue",
            claimed_value=spec.value,
            unit=spec.unit,
            tolerance_class=spec.tolerance_class,
            denominator_issue=True,
            spec_source=spec_source,
            notes=notes,
        )
    try:
        computed = evaluate_formula(spec.formula, values)
    except SandboxError as exc:
        notes.append(f"sandbox could not evaluate formula ({exc.code}): {exc.detail}")
        return NumericCheckResult(
            outcome="unverifiable",
            claimed_value=spec.value,
            unit=spec.unit,
            tolerance_class=spec.tolerance_class,
            spec_source=spec_source,
            notes=notes,
        )
    matched = within_tolerance(spec.value, computed, spec.tolerance_class, pol)
    notes.append(f"claimed {spec.value} vs computed {computed} ({spec.tolerance_class} tolerance)")
    return NumericCheckResult(
        outcome="match" if matched else "mismatch",
        claimed_value=spec.value,
        computed_value=computed,
        unit=spec.unit,
        tolerance_class=spec.tolerance_class,
        spec_source=spec_source,
        notes=notes,
    )


def verify_numeric_deterministically(
    claim: Claim,
    evidence: Sequence[Evidence],
    *,
    policy: TolerancePolicy | None = None,
) -> NumericCheckResult:
    """Pure fallback when no NumericSpec/values exist: checks units, denominators, and figures."""
    pol = policy or default_tolerance_policy()
    unit_msg = detect_unit_issue(claim.text, evidence, policy=pol)
    if unit_msg:
        return NumericCheckResult(outcome="unit_issue", unit_issue=True, notes=[unit_msg])
    denom_msg = detect_denominator_issue(claim.text, evidence)
    if denom_msg:
        return NumericCheckResult(
            outcome="denominator_issue", denominator_issue=True, notes=[denom_msg]
        )
    claim_nums = extract_numbers(strip_dates(claim.text))
    if not claim_nums:
        return NumericCheckResult(
            outcome="unverifiable", notes=["claim contains no non-date digit figures"]
        )
    supporting = [e for e in evidence if e.stance is Stance.SUPPORTS]
    refuting = [e for e in evidence if e.stance is Stance.REFUTES]
    if not supporting and not refuting:
        return NumericCheckResult(
            outcome="unverifiable",
            notes=["no supporting or refuting evidence available for numeric check"],
        )
    if refuting and not supporting:
        return NumericCheckResult(
            outcome="mismatch",
            notes=["decisive evidence refutes the numeric claim without supporting figures"],
        )
    all_grounded = all(not ungrounded_numbers(claim.text, e.excerpt) for e in supporting)
    if supporting and all_grounded:
        return NumericCheckResult(
            outcome="match",
            notes=["all non-date claim figures are grounded in supporting evidence"],
        )
    missing = sorted({n for e in supporting for n in ungrounded_numbers(claim.text, e.excerpt)})
    return NumericCheckResult(
        outcome="mismatch" if refuting else "unverifiable",
        notes=[f"supporting evidence missing claim figure(s): {', '.join(missing)}"],
    )


class NumericVerifierAgent(BaseAgent[NumericCheckInput, NumericCheckOutput]):
    agent_id = "A08"
    agent_version = "0.1.0"
    quarantined = False

    async def run(
        self, inp: NumericCheckInput, ctx: AgentContext
    ) -> AgentOutput[NumericCheckOutput]:
        pol = inp.tolerance_policy or default_tolerance_policy()
        if inp.spec is not None:
            res = evaluate_numeric_spec(
                inp.claim,
                inp.spec,
                inp.values,
                inp.evidence,
                policy=pol,
                spec_source="caller",
            )
            return AgentOutput(
                output=NumericCheckOutput(result=res),
                usage=Usage(),
                summary=f"Numeric check ({res.outcome}) using caller spec.",
                output_refs={"claim_ids": [inp.claim.claim_id]},
            )
        if inp.deterministic_only or not ctx.router.has_role(NUMERIC_PROMPT):
            res = verify_numeric_deterministically(inp.claim, inp.evidence, policy=pol)
            return AgentOutput(
                output=NumericCheckOutput(result=res),
                usage=Usage(),
                summary=f"Deterministic numeric check: {res.outcome}.",
                output_refs={"claim_ids": [inp.claim.claim_id]},
            )
        rendered = ctx.prompts.render(
            NUMERIC_PROMPT,
            claim_type=inp.claim.claim_type.value,
            impact=inp.claim.impact.value,
            claim_id=str(inp.claim.claim_id),
            claim_text=data_text(inp.claim.text, limit=600),
        )
        warnings: list[str] = []
        usage = Usage()
        try:
            reply = await ctx.router.complete(
                rendered.model_role,
                [Message("system", rendered.system), Message("user", rendered.user)],
                RawNumericSpec,
                ctx.governor,
                max_tokens=900,
            )
            usage = reply.usage
            if reply.repairs:
                warnings.append(f"model output needed {reply.repairs} repair attempt(s)")
            spec = _normalize_spec(reply.value)
            if spec is None:
                warnings.append("numeric_spec output incomplete; fell back to deterministic check")
                res = verify_numeric_deterministically(inp.claim, inp.evidence, policy=pol)
            else:
                res = evaluate_numeric_spec(
                    inp.claim,
                    spec,
                    inp.values,
                    inp.evidence,
                    policy=pol,
                    spec_source="llm",
                )
        except RouterError as exc:
            warnings.append(
                f"numeric_spec model failed ({exc.code.value}); used deterministic check"
            )
            res = verify_numeric_deterministically(inp.claim, inp.evidence, policy=pol)
        return AgentOutput(
            output=NumericCheckOutput(result=res),
            usage=usage,
            summary=f"Numeric verification: {res.outcome} ({res.spec_source}).",
            warnings=warnings,
            output_refs={"claim_ids": [inp.claim.claim_id]},
        )
