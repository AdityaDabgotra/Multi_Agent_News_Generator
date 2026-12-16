"""A10 Verdict Synthesizer."""

from pathlib import Path

from meridian.agents.a10_verdict.agent import VerdictSynthesizerAgent
from meridian.agents.a10_verdict.schemas import RawVerdictJustification, VerdictInput, VerdictOutput
from meridian.agents.a10_verdict.validator import validate_justification

PROMPTS_DIR = Path(__file__).parent / "prompts"

__all__ = [
    "PROMPTS_DIR",
    "RawVerdictJustification",
    "VerdictInput",
    "VerdictOutput",
    "VerdictSynthesizerAgent",
    "validate_justification",
]
