"""A17 News Summarizer (quarantined)."""

from pathlib import Path

from meridian.agents.a17_summarizer.agent import (
    NewsSummarizerAgent,
    deterministic_summary,
    extract_byline_author,
)
from meridian.agents.a17_summarizer.schemas import (
    RawArticleSummary,
    SummarizeInput,
    SummarizeOutput,
)

PROMPTS_DIR = Path(__file__).parent / "prompts"

__all__ = [
    "PROMPTS_DIR",
    "NewsSummarizerAgent",
    "RawArticleSummary",
    "SummarizeInput",
    "SummarizeOutput",
    "deterministic_summary",
    "extract_byline_author",
]
