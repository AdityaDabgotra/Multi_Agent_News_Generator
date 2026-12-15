"""Pure assembly of evidence records into a claim verdict (A10's deterministic core)."""

from meridian.synthesis.assembly import ClaimAssessment, EvidenceRecord, assess_claim
from meridian.synthesis.claim_selection import ClaimSelection, SkippedClaim, select_claims
from meridian.synthesis.verdict import (
    DEFAULT_RELIABILITY,
    ResearchFacts,
    build_verification,
    coverage_from_plan,
    coverage_proxy,
)

__all__ = [
    "DEFAULT_RELIABILITY",
    "ClaimAssessment",
    "ClaimSelection",
    "EvidenceRecord",
    "ResearchFacts",
    "SkippedClaim",
    "assess_claim",
    "build_verification",
    "coverage_from_plan",
    "coverage_proxy",
    "select_claims",
]
