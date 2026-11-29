"""Claim assessment: from labelled evidence records to a verdict (pure, deterministic).

This is the glue that the future Verdict Synthesizer (A10) will call. It chains:
  quote filter -> lineage (origin groups) -> evidence strength -> decision table.
Only evidence whose quote was verified verbatim is allowed to count.
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass
from uuid import UUID

from meridian.evidence import LineagePolicy, LineageResult, SourceDocument, analyze_lineage
from meridian.schemas import (
    AdversarialOutcome,
    Directness,
    Impact,
    Label,
    Stance,
    TemporalFlag,
    VerificationFeatures,
)
from meridian.schemas.verification import EvidenceStrength
from meridian.verification import (
    VerificationPolicy,
    WeightedEvidence,
    compute_strength,
    decide,
    default_policy,
)


@dataclass(frozen=True, slots=True)
class EvidenceRecord:
    """One stance-labelled evidence item plus the document it came from."""

    evidence_id: UUID
    document: SourceDocument
    stance: Stance
    directness: Directness
    reliability: float
    temporal_relevance: float = 1.0
    stance_quality: float = 1.0
    quote_verified: bool = True


@dataclass(frozen=True, slots=True)
class ClaimAssessment:
    label: Label
    rule_id: str
    reason: str
    strength: EvidenceStrength
    features: VerificationFeatures
    lineage: LineageResult
    counted_evidence_ids: tuple[UUID, ...]
    excluded_evidence_ids: tuple[UUID, ...]


def assess_claim(
    records: Sequence[EvidenceRecord],
    *,
    coverage: float,
    impact: Impact = Impact.LOW,
    needs_context: bool = False,
    temporal_flags: frozenset[TemporalFlag] = frozenset(),
    scope_mismatch: bool = False,
    adversarial: AdversarialOutcome = AdversarialOutcome.NOT_RUN,
    policy: VerificationPolicy | None = None,
    lineage_policy: LineagePolicy | None = None,
) -> ClaimAssessment:
    policy = policy or default_policy()

    counted = [r for r in records if r.quote_verified]
    excluded = tuple(r.evidence_id for r in records if not r.quote_verified)

    docs_by_id: dict[UUID, SourceDocument] = {}
    for record in counted:
        docs_by_id.setdefault(record.document.doc_id, record.document)
    lineage = analyze_lineage(list(docs_by_id.values()), lineage_policy)

    weighted = [
        WeightedEvidence(
            evidence_id=r.evidence_id,
            origin_group_id=lineage.group_of(r.document.doc_id),
            stance=r.stance,
            directness=r.directness,
            reliability=r.reliability,
            temporal_relevance=r.temporal_relevance,
            stance_quality=r.stance_quality,
        )
        for r in counted
    ]
    strength = compute_strength(weighted, coverage, policy)

    support_groups = {w.origin_group_id for w in weighted if w.stance is Stance.SUPPORTS}
    circular = bool(support_groups & lineage.circular_group_ids)

    features = VerificationFeatures(
        strength=strength,
        impact=impact,
        needs_context=needs_context,
        temporal_flags=temporal_flags,
        scope_mismatch=scope_mismatch,
        circular_sourcing=circular,
        adversarial=adversarial,
    )
    decision = decide(features, policy)
    return ClaimAssessment(
        label=decision.label,
        rule_id=decision.rule_id,
        reason=decision.reason,
        strength=strength,
        features=features,
        lineage=lineage,
        counted_evidence_ids=tuple(r.evidence_id for r in counted),
        excluded_evidence_ids=excluded,
    )
