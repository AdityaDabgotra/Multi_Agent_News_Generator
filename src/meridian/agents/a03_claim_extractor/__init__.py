"""A03 Claim Extractor."""

from pathlib import Path

from meridian.agents.a03_claim_extractor.agent import ClaimExtractorAgent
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
    "RawClaim",
    "ReanchoredClaim",
]
