"""Schemas for A17 News Summarizer (quarantined)."""

from __future__ import annotations

from datetime import datetime
from typing import Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field

from meridian.schemas import MeridianModel


class RawArticleSummary(BaseModel):
    """LLM-facing schema for summarize_article@1."""

    model_config = ConfigDict(extra="ignore")

    summary: str = ""
    key_points: list[str] = Field(default_factory=list)
    author_in_text: str | None = None
    published_date_in_text: str | None = None


class SummarizeInput(MeridianModel):
    article_id: UUID
    title: str = Field(default="Untitled", max_length=300)
    url: str = Field(default="", max_length=500)
    author: str | None = Field(default=None, max_length=200)
    published_at: datetime | None = None
    article_text: str = Field(min_length=1)
    max_points: int = Field(default=4, ge=1, le=8)
    deterministic_only: bool = False


class SummarizeOutput(MeridianModel):
    article_id: UUID
    summary: str = Field(min_length=1, max_length=1000)
    key_points: list[str] = Field(default_factory=list, max_length=8)
    detected_author: str | None = None
    detected_published_date: str | None = None
    summary_source: Literal["llm", "deterministic"] = "deterministic"
