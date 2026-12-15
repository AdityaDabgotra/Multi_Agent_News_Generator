"""From a research run to a verification result (pure, deterministic, no model).

Chain: evidence items with origin groups -> weights -> evidence strength -> decision table. Nothing
here reads page text or calls a model; the label comes only from ``verification.decide``.

Three inputs are PROXIES until the planned agents exist, and every one is documented as such:
* ``reliability``: a per-source-type default (no source profiles yet);
* ``coverage``: how many independent origins were read, capped when the research stopped early (no
  planner and no must-answer questions yet);
* temporal flags, scope mismatch and the adversarial outcome: not computed yet (empty / not run).
All the numbers are hypotheses to tune on a dev split, never on a locked test split.
"""

from __future__ import annotations

from collections.abc import Collection, Mapping, Sequence
from dataclasses import dataclass
from datetime import datetime
from uuid import UUID

from meridian.core.ids import uuid7
from meridian.schemas import (
    AdversarialOutcome,
    Claim,
    Evidence,
    Label,
    SourceType,
    Stance,
    TemporalFlag,
    VerificationFeatures,
    VerificationResult,
)
from meridian.verification import (
    VerificationPolicy,
    WeightedEvidence,
    compute_strength,
    decide,
    default_policy,
)
from meridian.verification.strength import item_weight

# Hypotheses, not measurements: how much to trust a source of this type before any profile exists.
DEFAULT_RELIABILITY: Mapping[SourceType, float] = {
    SourceType.PRIMARY_OFFICIAL: 0.9,
    SourceType.PRIMARY_ORIGINAL_REPORTING: 0.85,
    SourceType.ACADEMIC: 0.85,
    SourceType.FACT_CHECK: 0.8,
    SourceType.SECONDARY: 0.7,
    SourceType.AGGREGATOR: 0.4,
    SourceType.SOCIAL: 0.3,
}
TARGET_ORIGINS = 3  # reading this many independent origins counts as full coverage
INCOMPLETE_COVERAGE_CAP = 0.5  # below the default minimum: an interrupted run cannot conclude
PIPELINE_VERSION = "meridian-0.1-research"


@dataclass(frozen=True, slots=True)
class ResearchFacts:
    """What the research run says about itself (plain values, so this module stays pure)."""

    origins_read: int  # independent origin groups among the pages that were read
    complete: bool  # the run ended by its own rules, not by a failure or a budget stop
    circular_origin_ids: frozenset[UUID] = frozenset()


def coverage_proxy(facts: ResearchFacts, target: int = TARGET_ORIGINS) -> float:
    """Share of the target number of independent origins that were read; capped if interrupted."""
    if target < 1:
        raise ValueError("target must be at least 1")
    coverage = min(1.0, facts.origins_read / target)
    return coverage if facts.complete else min(coverage, INCOMPLETE_COVERAGE_CAP)


def coverage_from_plan(
    *,
    must_answer_total: int,
    must_answer_answered: int,
    optional_total: int = 0,
    optional_answered: int = 0,
    expected_source_types: Collection[SourceType] = frozenset(),
    seen_source_types: Collection[SourceType] = frozenset(),
    complete: bool = True,
) -> float:
    """Coverage from answered verification questions and source-type diversity (blueprint 5.6)."""
    if must_answer_total < 0 or optional_total < 0:
        raise ValueError("question totals must be >= 0")
    weighted_total = must_answer_total * 2.0 + optional_total * 1.0
    if weighted_total == 0:
        return 0.0
    answered_must = min(max(0, must_answer_answered), must_answer_total)
    answered_opt = min(max(0, optional_answered), optional_total)
    q_score = (answered_must * 2.0 + answered_opt * 1.0) / weighted_total
    expected = set(expected_source_types)
    if expected:
        diversity = 0.5 + 0.5 * (len(expected & set(seen_source_types)) / len(expected))
    else:
        diversity = 1.0
    coverage = min(1.0, q_score * diversity)
    return coverage if complete else min(coverage, INCOMPLETE_COVERAGE_CAP)


def _weighted(
    evidence: Sequence[Evidence], reliability: Mapping[SourceType, float]
) -> list[WeightedEvidence]:
    items: list[WeightedEvidence] = []
    for e in evidence:
        if e.origin_group_id is None:
            raise ValueError(f"evidence {e.evidence_id} has no origin group")
        items.append(
            WeightedEvidence(
                evidence_id=e.evidence_id,
                origin_group_id=e.origin_group_id,
                stance=e.stance,
                directness=e.directness,
                reliability=reliability.get(e.evidence_type, 0.5),
            )
        )
    return items


def _best_per_group(
    items: Sequence[WeightedEvidence], stance: Stance, policy: VerificationPolicy
) -> list[UUID]:
    best: dict[UUID, tuple[float, UUID]] = {}
    for item in items:
        if item.stance is not stance:
            continue
        weight = item_weight(item, policy)
        if item.origin_group_id not in best or weight > best[item.origin_group_id][0]:
            best[item.origin_group_id] = (weight, item.evidence_id)
    return [evidence_id for _, evidence_id in sorted(best.values(), key=lambda t: -t[0])]


def _missing_information(
    strength_has_primary: bool, facts: ResearchFacts, adversarial: AdversarialOutcome, direct: int
) -> list[str]:
    missing: list[str] = []
    if direct == 0:
        missing.append("no page directly states or contradicts the claim")
    if not strength_has_primary:
        missing.append("no primary or official source was found")
    if facts.origins_read < TARGET_ORIGINS:
        missing.append(f"only {facts.origins_read} independent origin(s) were read")
    if not facts.complete:
        missing.append("the research stopped early (failure or budget)")
    if adversarial is AdversarialOutcome.NOT_RUN:
        missing.append("no adversarial (refutation-seeking) check was run")
    return missing


def build_verification(
    claim: Claim,
    evidence: Sequence[Evidence],
    facts: ResearchFacts,
    *,
    now: datetime,
    policy: VerificationPolicy | None = None,
    reliability: Mapping[SourceType, float] | None = None,
    adversarial: AdversarialOutcome = AdversarialOutcome.NOT_RUN,
    temporal_flags: frozenset[TemporalFlag] = frozenset(),
    scope_mismatch: bool = False,
    excluded_evidence_ids: Collection[UUID] = frozenset(),
    plan_coverage: float | None = None,
    pipeline_version: str = PIPELINE_VERSION,
    verification_id: UUID | None = None,
) -> VerificationResult:
    """The verification of ONE claim from the evidence of one research run."""
    policy = policy or default_policy()
    counted = [e for e in evidence if e.evidence_id not in excluded_evidence_ids]
    items = _weighted(counted, reliability or DEFAULT_RELIABILITY)
    if plan_coverage is not None:
        if not 0.0 <= plan_coverage <= 1.0:
            raise ValueError("plan_coverage must be in [0, 1]")
        cov = plan_coverage if facts.complete else min(plan_coverage, INCOMPLETE_COVERAGE_CAP)
        cov_source = "from plan questions"
    else:
        cov = coverage_proxy(facts)
        cov_source = "proxy: independent origins read"
    strength = compute_strength(items, cov, policy)
    support_groups = {i.origin_group_id for i in items if i.stance is Stance.SUPPORTS}
    features = VerificationFeatures(
        strength=strength,
        impact=claim.impact,
        needs_context=claim.needs_context,
        temporal_flags=temporal_flags,
        scope_mismatch=scope_mismatch,
        circular_sourcing=bool(support_groups & facts.circular_origin_ids),
        adversarial=adversarial,
    )
    decision = decide(features, policy)
    direct = sum(1 for i in items if i.stance in (Stance.SUPPORTS, Stance.REFUTES))
    justification = (
        f"{decision.label.value} by rule {decision.rule_id}: {decision.reason}. "
        f"{strength.n_support_groups} credible independent origin(s) support the claim "
        f"(mass {strength.support_mass:.2f}) and {strength.n_refute_groups} refute it "
        f"(mass {strength.refute_mass:.2f}); coverage {strength.coverage:.2f} "
        f"({cov_source}). Written by code from the rule table, not by a model."
    )
    return VerificationResult(
        verification_id=verification_id or uuid7(),
        claim_id=claim.claim_id,
        label=decision.label,
        rule_id=decision.rule_id,
        strength=strength,
        key_evidence_ids=_best_per_group(items, Stance.SUPPORTS, policy),
        refuting_evidence_ids=_best_per_group(items, Stance.REFUTES, policy),
        missing_information=_missing_information(
            strength.has_primary_support or strength.has_primary_refute,
            facts,
            adversarial,
            direct,
        ),
        adversarial_outcome=adversarial,
        justification=justification,
        computed_at=now,
        claim_version=claim.claim_version,
        pipeline_version=pipeline_version,
    )


__all__ = [
    "DEFAULT_RELIABILITY",
    "INCOMPLETE_COVERAGE_CAP",
    "PIPELINE_VERSION",
    "TARGET_ORIGINS",
    "Label",
    "ResearchFacts",
    "build_verification",
    "coverage_from_plan",
    "coverage_proxy",
]
