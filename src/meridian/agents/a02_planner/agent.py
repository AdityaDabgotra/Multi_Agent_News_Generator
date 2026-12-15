"""A02 Investigation and Claim Planner (privileged: sees Claim data only, never raw pages)."""

from __future__ import annotations

from uuid import UUID

from pydantic import ValidationError

from meridian.agents.a02_planner.schemas import (
    ClaimPlan,
    ClaimPlanInput,
    ClaimPlanOutput,
    ClaimPriority,
    InvestigationPlan,
    InvestigationPlanInput,
    InvestigationPlanOutput,
    PlanFlag,
    RawClaimPlan,
    RawInvestigationPlan,
    VerificationQuestion,
)
from meridian.agents.a02_planner.templates import (
    template_claim_plan,
    template_investigation_plan,
)
from meridian.agents.base import AgentContext, AgentOutput, BaseAgent
from meridian.models import Message, RouterError
from meridian.prompting import data_text
from meridian.schemas import SourceType, Usage

CLAIM_PROMPT = "plan_claim"
INVESTIGATION_PROMPT = "plan_investigation"


def _format_period(start: object, end: object) -> str:
    if start is None and end is None:
        return "unspecified"
    return f"{start or '?'} to {end or '?'}"


def _normalize_claim_plan(raw: RawClaimPlan, inp: ClaimPlanInput) -> ClaimPlan | None:
    fallback = template_claim_plan(
        inp.claim, max_questions=inp.max_questions, max_tool_calls=inp.max_tool_calls
    )
    questions: list[VerificationQuestion] = []
    for idx, q in enumerate(raw.questions[: inp.max_questions], start=1):
        text = " ".join(q.question.split())[:300]
        if len(text) < 5:
            continue
        etypes = list(dict.fromkeys(q.evidence_types))[:5] or [
            SourceType.PRIMARY_OFFICIAL,
            SourceType.SECONDARY,
        ]
        questions.append(
            VerificationQuestion(
                question_id=f"q{idx}",
                question=text,
                must_answer=q.must_answer,
                evidence_types=etypes,
            )
        )
    if not questions:
        return None
    targets = [t.strip()[:120] for t in raw.primary_targets if t.strip()][:8]
    angles = [a.strip()[:200] for a in raw.refutation_angles if a.strip()][:4]
    for fallback_angle in fallback.refutation_angles:
        if len(angles) >= 2:
            break
        if fallback_angle not in angles:
            angles.append(fallback_angle)
    flags: list[PlanFlag] = list(dict.fromkeys(raw.flags))[:7]
    requested_calls = (
        raw.planned_tool_calls if raw.planned_tool_calls is not None else len(questions) * 3
    )
    planned_calls = max(1, min(inp.max_tool_calls, requested_calls))
    try:
        return ClaimPlan(
            claim_id=inp.claim.claim_id,
            questions=questions,
            primary_targets=targets,
            refutation_angles=angles,
            flags=flags,
            planned_tool_calls=planned_calls,
            plan_source="llm",
        )
    except ValidationError:
        return None


def _normalize_investigation_plan(
    raw: RawInvestigationPlan, inp: InvestigationPlanInput
) -> InvestigationPlan:
    fallback = template_investigation_plan(inp.claims, profile=inp.profile)
    by_id: dict[UUID, ClaimPriority] = {}
    valid_ids = {c.claim_id: c for c in inp.claims}
    for entry in raw.prioritized_claims:
        try:
            cid = UUID(entry.claim_id)
        except ValueError:
            continue
        if cid not in valid_ids or cid in by_id:
            continue
        rationale = " ".join(entry.rationale.split())[:200] or "prioritized by planner"
        by_id[cid] = ClaimPriority(claim_id=cid, priority=entry.priority, rationale=rationale)
    ordered = sorted(by_id.values(), key=lambda p: p.priority)
    for item in fallback.prioritized_claims:
        if item.claim_id not in by_id:
            ordered.append(item)
    renumbered = [
        ClaimPriority(claim_id=p.claim_id, priority=idx, rationale=p.rationale)
        for idx, p in enumerate(ordered, start=1)
    ]
    notes = [" ".join(n.split())[:200] for n in raw.notes if n.strip()][:10]
    return InvestigationPlan(
        recommended_profile=raw.recommended_profile or fallback.recommended_profile,
        prioritized_claims=renumbered,
        notes=notes,
        plan_source="llm",
    )


class ClaimPlannerAgent(BaseAgent[ClaimPlanInput, ClaimPlanOutput]):
    agent_id = "A02"
    agent_version = "0.1.0"
    quarantined = False

    async def run(self, inp: ClaimPlanInput, ctx: AgentContext) -> AgentOutput[ClaimPlanOutput]:
        if inp.use_template_only:
            plan = template_claim_plan(
                inp.claim, max_questions=inp.max_questions, max_tool_calls=inp.max_tool_calls
            )
            return AgentOutput(
                output=ClaimPlanOutput(plan=plan),
                usage=Usage(),
                summary=f"Template plan with {len(plan.questions)} questions.",
                output_refs={"claim_ids": [inp.claim.claim_id]},
            )
        start, end = inp.claim.reference_period
        rendered = ctx.prompts.render(
            CLAIM_PROMPT,
            claim_type=inp.claim.claim_type.value,
            impact=inp.claim.impact.value,
            period=_format_period(start, end),
            max_questions=inp.max_questions,
            max_tool_calls=inp.max_tool_calls,
            claim_id=str(inp.claim.claim_id),
            claim_text=data_text(inp.claim.text, limit=600),
            prior_verdict_hint=data_text(inp.prior_verdict_hint, limit=200)
            if inp.prior_verdict_hint
            else "",
        )
        warnings: list[str] = []
        try:
            result = await ctx.router.complete(
                rendered.model_role,
                [Message("system", rendered.system), Message("user", rendered.user)],
                RawClaimPlan,
                ctx.governor,
                max_tokens=1200,
            )
            usage = result.usage
            if result.repairs:
                warnings.append(f"model output needed {result.repairs} repair attempt(s)")
            normalized = _normalize_claim_plan(result.value, inp)
            if normalized is None:
                warnings.append("planner output had no usable questions; fell back to template")
                plan = template_claim_plan(
                    inp.claim, max_questions=inp.max_questions, max_tool_calls=inp.max_tool_calls
                )
            else:
                plan = normalized
        except RouterError as exc:
            warnings.append(f"planner model failed ({exc.code.value}); fell back to template")
            usage = Usage()
            plan = template_claim_plan(
                inp.claim, max_questions=inp.max_questions, max_tool_calls=inp.max_tool_calls
            )
        return AgentOutput(
            output=ClaimPlanOutput(plan=plan),
            usage=usage,
            summary=(
                f"Planned {len(plan.questions)} question(s) via {plan.plan_source} "
                f"(cap {plan.planned_tool_calls} tool calls)."
            ),
            warnings=warnings,
            output_refs={"claim_ids": [inp.claim.claim_id]},
        )


class InvestigationPlannerAgent(BaseAgent[InvestigationPlanInput, InvestigationPlanOutput]):
    agent_id = "A02"
    agent_version = "0.1.0"
    quarantined = False

    async def run(
        self, inp: InvestigationPlanInput, ctx: AgentContext
    ) -> AgentOutput[InvestigationPlanOutput]:
        if inp.use_template_only:
            plan = template_investigation_plan(inp.claims, profile=inp.profile)
            return AgentOutput(
                output=InvestigationPlanOutput(plan=plan),
                usage=Usage(),
                summary=f"Template investigation plan for {len(inp.claims)} claim(s).",
                output_refs={"claim_ids": [c.claim_id for c in inp.claims]},
            )
        claims_data = [
            {
                "id": str(c.claim_id),
                "type": c.claim_type.value,
                "impact": c.impact.value,
                "verifiable": str(c.verifiable).lower(),
                "worthiness": f"{c.check_worthiness:.2f}",
                "text": data_text(c.text, limit=300),
            }
            for c in inp.claims
        ]
        rendered = ctx.prompts.render(
            INVESTIGATION_PROMPT,
            profile=inp.profile,
            claim_count=len(inp.claims),
            claims=claims_data,
        )
        warnings: list[str] = []
        try:
            result = await ctx.router.complete(
                rendered.model_role,
                [Message("system", rendered.system), Message("user", rendered.user)],
                RawInvestigationPlan,
                ctx.governor,
                max_tokens=1500,
            )
            usage = result.usage
            plan = _normalize_investigation_plan(result.value, inp)
            if result.repairs:
                warnings.append(f"model output needed {result.repairs} repair attempt(s)")
        except RouterError as exc:
            warnings.append(f"planner model failed ({exc.code.value}); fell back to template")
            usage = Usage()
            plan = template_investigation_plan(inp.claims, profile=inp.profile)
        return AgentOutput(
            output=InvestigationPlanOutput(plan=plan),
            usage=usage,
            summary=(
                f"Prioritized {len(plan.prioritized_claims)} claim(s) via {plan.plan_source} "
                f"(profile {plan.recommended_profile})."
            ),
            warnings=warnings,
            output_refs={"claim_ids": [p.claim_id for p in plan.prioritized_claims]},
        )
