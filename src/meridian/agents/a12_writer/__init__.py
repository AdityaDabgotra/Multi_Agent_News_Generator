"""A12 Story Writer."""

from pathlib import Path

from meridian.agents.a12_writer.agent import StoryWriterAgent
from meridian.agents.a12_writer.schemas import (
    Genre,
    LedgerEntry,
    RawArticleSentence,
    RawGeneratedArticle,
    WriterInput,
    WriterOutput,
)

PROMPTS_DIR = Path(__file__).parent / "prompts"

__all__ = [
    "PROMPTS_DIR",
    "Genre",
    "LedgerEntry",
    "RawArticleSentence",
    "RawGeneratedArticle",
    "StoryWriterAgent",
    "WriterInput",
    "WriterOutput",
]
