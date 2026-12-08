"""A04 passage reader (quarantined half of the Research Agent)."""

from pathlib import Path

from meridian.agents.a04_reader.agent import PassageReaderAgent, data_text, relevance
from meridian.agents.a04_reader.chunking import split_chunks
from meridian.agents.a04_reader.schemas import (
    MAX_PASSAGE_CHARS,
    CandidatePassage,
    DroppedPassage,
    ReaderInput,
    ReaderOutput,
    ReaderReply,
)

PROMPTS_DIR = Path(__file__).parent / "prompts"

__all__ = [
    "MAX_PASSAGE_CHARS",
    "PROMPTS_DIR",
    "CandidatePassage",
    "DroppedPassage",
    "PassageReaderAgent",
    "ReaderInput",
    "ReaderOutput",
    "ReaderReply",
    "data_text",
    "relevance",
    "split_chunks",
]
