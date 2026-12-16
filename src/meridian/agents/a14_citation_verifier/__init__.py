"""A14 Citation Integrity Verifier."""

from pathlib import Path

from meridian.agents.a14_citation_verifier.agent import CitationVerifierAgent
from meridian.agents.a14_citation_verifier.schemas import (
    CitationFailReason,
    CitationVerifyInput,
    CitationVerifyOutput,
    RawBorderlineReply,
    SentenceCitationCheck,
)

PROMPTS_DIR = Path(__file__).parent / "prompts"

__all__ = [
    "PROMPTS_DIR",
    "CitationFailReason",
    "CitationVerifierAgent",
    "CitationVerifyInput",
    "CitationVerifyOutput",
    "RawBorderlineReply",
    "SentenceCitationCheck",
]
