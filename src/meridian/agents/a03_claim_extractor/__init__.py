"""A03 Claim Extractor."""

from pathlib import Path

from meridian.agents.a03_claim_extractor.agent import ClaimExtractorAgent
from meridian.agents.a03_claim_extractor.impact import (
    ImpactPolicy,
    assess_impact,
    default_impact,
    default_impact_policy,
    load_impact_policy,
)
from meridian.agents.a03_claim_extractor.schemas import (
    ClaimExtractionInput,
    ClaimExtractionOutput,
    DroppedClaim,
    ExtractedClaims,
    RawClaim,
    ReanchoredClaim,
)

PROMPTS_DIR = Path(__file__).parent / "prompts"

__all__ = [
    "PROMPTS_DIR",
    "ClaimExtractionInput",
    "ClaimExtractionOutput",
    "ClaimExtractorAgent",
    "DroppedClaim",
    "ExtractedClaims",
    "ImpactPolicy",
    "RawClaim",
    "ReanchoredClaim",
    "assess_impact",
    "default_impact",
    "default_impact_policy",
    "load_impact_policy",
]
