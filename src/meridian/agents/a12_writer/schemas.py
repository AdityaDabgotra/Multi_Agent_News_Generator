"""Schemas for A12 Story Writer."""

from __future__ import annotations

from typing import Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field

from meridian.schemas import (
    ArticleSentence,
    Claim,
    Evidence,
    GeneratedArticle,
    MeridianModel,
    VerificationResult,
)

Genre = Literal["news", "profile", "commentary", "explainer", "verification_report"]


class LedgerEntry(MeridianModel):
    claim: Claim
    verification: VerificationResult
    evidence: list[Evidence] = Field(default_factory=list)


class RawArticleSentence(BaseModel):
    model_config = ConfigDict(extra="ignore")

    text: str = ""
    kind: Literal["claim", "connective", "attribution", "uncertainty_note"] = "claim"
    claim_ids: list[str] = Field(default_factory=list)
    evidence_ids: list[str] = Field(default_factory=list)


class RawGeneratedArticle(BaseModel):
    """LLM-facing schema for write_news@1."""

    model_config = ConfigDict(extra="ignore")

    headline: str = ""
    sentences: list[RawArticleSentence] = Field(default_factory=list)
    unknowns: list[str] = Field(default_factory=list)


class WriterInput(MeridianModel):
    ledger: list[LedgerEntry] = Field(default_factory=list)
    genre: Genre = "news"
    min_supported_claims: int = Field(default=3, ge=0, le=50)
    unknowns: list[str] = Field(default_factory=list)
    event_id: UUID | None = None
    version: int = Field(default=1, ge=1)
    revision_feedback: list[str] = Field(default_factory=list)
    deterministic_only: bool = False


class WriterOutput(MeridianModel):
    refused: bool = False
    refusal_reason: str | None = None
    article: GeneratedArticle | None = None
    writer_source: Literal["llm", "deterministic"] = "deterministic"
    writer_family: str | None = None
    warnings: list[str] = Field(default_factory=list)


__all__ = [
    "ArticleSentence",
    "GeneratedArticle",
    "Genre",
    "LedgerEntry",
    "RawArticleSentence",
    "RawGeneratedArticle",
    "WriterInput",
    "WriterOutput",
]
