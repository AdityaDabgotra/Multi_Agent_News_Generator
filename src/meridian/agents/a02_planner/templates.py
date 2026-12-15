"""Deterministic template plans keyed by ClaimType (fallback for A02)."""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass

from meridian.agents.a02_planner.schemas import (
    ClaimPlan,
    ClaimPriority,
    InvestigationPlan,
    PlanFlag,
    ProfileName,
    VerificationQuestion,
)
from meridian.schemas import Claim, ClaimType, Impact, SourceType


@dataclass(frozen=True, slots=True)
class _ClaimTemplate:
    questions: tuple[tuple[str, bool, tuple[SourceType, ...]], ...]
    primary_targets: tuple[str, ...]
    refutation_angles: tuple[str, ...]
    flags: tuple[PlanFlag, ...]


_OFFICIAL_AND_REPORTING = (
    SourceType.PRIMARY_OFFICIAL,
    SourceType.PRIMARY_ORIGINAL_REPORTING,
    SourceType.SECONDARY,
)
_REPORTING_AND_FACTCHECK = (
    SourceType.PRIMARY_ORIGINAL_REPORTING,
    SourceType.SECONDARY,
    SourceType.FACT_CHECK,
)

_TEMPLATES: dict[ClaimType, _ClaimTemplate] = {
    ClaimType.EVENT: _ClaimTemplate(
        questions=(
            ("Did the described event occur as stated?", True, _OFFICIAL_AND_REPORTING),
            ("When and where did the event take place?", True, _OFFICIAL_AND_REPORTING),
            (
                "Are independent primary or original reports consistent with the claim?",
                False,
                _REPORTING_AND_FACTCHECK,
            ),
        ),
        primary_targets=("official statement", "on-scene or original news report"),
        refutation_angles=(
            "Search for official denials, corrections, or retractions",
            "Check if the event happened on a different date or involved different parties",
        ),
        flags=(PlanFlag.ORIGIN_TRACING,),
    ),
    ClaimType.STATISTIC: _ClaimTemplate(
        questions=(
            (
                "What official dataset or primary release reports this figure?",
                True,
                (SourceType.PRIMARY_OFFICIAL, SourceType.ACADEMIC),
            ),
            (
                "Do the unit, denominator, and reference period match the claim?",
                True,
                (SourceType.PRIMARY_OFFICIAL, SourceType.ACADEMIC, SourceType.FACT_CHECK),
            ),
            (
                "Do independent secondary reports cite the same source figure?",
                False,
                _REPORTING_AND_FACTCHECK,
            ),
        ),
        primary_targets=("national statistics release", "audited dataset or regulatory filing"),
        refutation_angles=(
            "Check for unit, percentage-point, or base-year mismatches",
            "Look for revised or later-superseded official figures",
        ),
        flags=(PlanFlag.STATISTICS, PlanFlag.TEMPORAL),
    ),
    ClaimType.QUOTE: _ClaimTemplate(
        questions=(
            (
                "Did the named speaker utter the quoted words verbatim?",
                True,
                (SourceType.PRIMARY_OFFICIAL, SourceType.PRIMARY_ORIGINAL_REPORTING),
            ),
            (
                "Does surrounding context alter the meaning of the quote?",
                True,
                _REPORTING_AND_FACTCHECK,
            ),
        ),
        primary_targets=("official transcript", "video or verbatim interview record"),
        refutation_angles=(
            "Search for full transcript showing selective editing or missing qualifier",
            "Check whether the speaker denied or corrected the attributed quote",
        ),
        flags=(PlanFlag.QUOTE_CHECK, PlanFlag.ORIGIN_TRACING),
    ),
    ClaimType.ATTRIBUTION: _ClaimTemplate(
        questions=(
            (
                "Is there a primary record of the attributed statement or decision?",
                True,
                _OFFICIAL_AND_REPORTING,
            ),
            (
                "Do multiple independent witnesses or outlets confirm the attribution?",
                True,
                _REPORTING_AND_FACTCHECK,
            ),
        ),
        primary_targets=("official press release", "public filing or transcript"),
        refutation_angles=(
            "Search for denials or clarifications by the named source",
            "Verify whether all outlets trace back to one unverified report",
        ),
        flags=(PlanFlag.ORIGIN_TRACING, PlanFlag.QUOTE_CHECK),
    ),
    ClaimType.CAUSAL: _ClaimTemplate(
        questions=(
            (
                "Is there empirical or official evidence establishing the causal link?",
                True,
                (SourceType.ACADEMIC, SourceType.PRIMARY_OFFICIAL),
            ),
            (
                "Do independent domain studies or agencies rule out confounding causes?",
                True,
                (SourceType.ACADEMIC, SourceType.FACT_CHECK),
            ),
            (
                "Is the observed timing consistent with the proposed cause?",
                False,
                _REPORTING_AND_FACTCHECK,
            ),
        ),
        primary_targets=("peer-reviewed study", "official investigation report"),
        refutation_angles=(
            "Search for alternative explanations or confounding factors",
            "Check whether studies show correlation only rather than causation",
        ),
        flags=(PlanFlag.STATISTICS,),
    ),
    ClaimType.PREDICTION: _ClaimTemplate(
        questions=(
            (
                "What official forecast or stated plan underlies this projection?",
                True,
                _OFFICIAL_AND_REPORTING,
            ),
            (
                "Have subsequent developments already invalidated the forecast?",
                False,
                _REPORTING_AND_FACTCHECK,
            ),
        ),
        primary_targets=("official forecast or policy document",),
        refutation_angles=(
            "Search for competing official or expert forecasts",
            "Check for updated announcements revising the timeline",
        ),
        flags=(PlanFlag.TEMPORAL,),
    ),
    ClaimType.OPINION: _ClaimTemplate(
        questions=(
            (
                "Is this statement an attributed viewpoint rather than an empirical fact?",
                True,
                _REPORTING_AND_FACTCHECK,
            ),
        ),
        primary_targets=("original publication or speaker statement",),
        refutation_angles=(
            "Check whether the viewpoint is misattributed",
            "Verify any embedded factual premise separately",
        ),
        flags=(PlanFlag.QUOTE_CHECK,),
    ),
    ClaimType.DEFINITION: _ClaimTemplate(
        questions=(
            (
                "How do authoritative standards, statutes, or glossaries define this term?",
                True,
                (SourceType.PRIMARY_OFFICIAL, SourceType.ACADEMIC),
            ),
            (
                "Does the claim apply the definition accurately in context?",
                True,
                _REPORTING_AND_FACTCHECK,
            ),
        ),
        primary_targets=("statute or regulatory definition", "academic reference"),
        refutation_angles=(
            "Check for differing legal or technical definitions across jurisdictions",
            "Search for authoritative corrections on misuse of the term",
        ),
        flags=(PlanFlag.LEGAL,),
    ),
}

_IMPACT_ORDER = {Impact.HIGH: 0, Impact.MEDIUM: 1, Impact.LOW: 2}


def template_claim_plan(
    claim: Claim,
    *,
    max_questions: int = 5,
    max_tool_calls: int = 12,
) -> ClaimPlan:
    """Build a deterministic ClaimPlan from the claim's type and flags."""
    tmpl = _TEMPLATES[claim.claim_type]
    questions = [
        VerificationQuestion(
            question_id=f"q{idx}",
            question=text,
            must_answer=must,
            evidence_types=list(types),
        )
        for idx, (text, must, types) in enumerate(tmpl.questions[:max_questions], start=1)
    ]
    flags = list(tmpl.flags)
    if claim.reference_period != (None, None) and PlanFlag.TEMPORAL not in flags:
        flags.append(PlanFlag.TEMPORAL)
    planned_calls = min(max_tool_calls, max(2, len(questions) * 3))
    return ClaimPlan(
        claim_id=claim.claim_id,
        questions=questions,
        primary_targets=list(tmpl.primary_targets),
        refutation_angles=list(tmpl.refutation_angles[:4]),
        flags=flags,
        planned_tool_calls=planned_calls,
        plan_source="template",
    )


def template_investigation_plan(
    claims: Sequence[Claim],
    *,
    profile: ProfileName = "standard",
) -> InvestigationPlan:
    """Order verifiable claims first by impact, check-worthiness, and article position."""
    indexed = list(enumerate(claims))
    indexed.sort(
        key=lambda item: (
            0 if item[1].verifiable else 1,
            _IMPACT_ORDER[item[1].impact],
            -item[1].check_worthiness,
            item[0],
        )
    )
    prioritized = [
        ClaimPriority(
            claim_id=claim.claim_id,
            priority=rank,
            rationale=(
                f"{claim.impact.value} impact, check-worthiness {claim.check_worthiness:.2f}"
                if claim.verifiable
                else f"non-verifiable ({claim.non_verifiable_reason or 'opinion/prediction'})"
            ),
        )
        for rank, (_, claim) in enumerate(indexed, start=1)
    ]
    recommended = profile
    if profile == "lightweight" and any(c.impact is Impact.HIGH for c in claims):
        recommended = "standard"
    return InvestigationPlan(
        recommended_profile=recommended,
        prioritized_claims=prioritized,
        notes=["prioritized deterministically by verifiability, impact, and check-worthiness"],
        plan_source="template",
    )
