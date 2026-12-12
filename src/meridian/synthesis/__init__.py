"""Pure assembly of evidence records into a claim verdict (A10's deterministic core)."""

from meridian.synthesis.assembly import ClaimAssessment, EvidenceRecord, assess_claim
from meridian.synthesis.verdict import (
    DEFAULT_RELIABILITY,
    ResearchFacts,
    build_verification,
    coverage_proxy,
)

__all__ = [
    "DEFAULT_RELIABILITY",
    "ClaimAssessment",
    "EvidenceRecord",
    "ResearchFacts",
    "assess_claim",
    "build_verification",
    "coverage_proxy",
]
