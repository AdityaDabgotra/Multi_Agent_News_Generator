"""Schemas for A14 Citation Integrity Verifier."""

from __future__ import annotations

from typing import Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field

from meridian.agents.a12_writer.schemas import LedgerEntry
from meridian.schemas import GeneratedArticle, MeridianModel

CitationFailReason = Literal[
    "missing_claim_ids",
    "unknown_claim_id",
    "missing_evidence_ids",
    "unknown_evidence_id",
    "unverified_evidence",
    "fabricated_quote",
    "number_mismatch",
    "label_incompatible",
    "borderline_not_supported",
]


class SentenceCitationCheck(MeridianModel):
    index: int = Field(ge=0)
    passed: bool
    reasons: list[CitationFailReason] = Field(default_factory=list)
    detail: str = ""


class RawBorderlineReply(BaseModel):
    """LLM-facing schema for citation_borderline@1."""

    model_config = ConfigDict(extra="ignore")

    verdict: Literal["supported", "partially", "not_supported"] = "supported"
    differences: list[str] = Field(default_factory=list)


class CitationVerifyInput(MeridianModel):
    article: GeneratedArticle
    ledger: list[LedgerEntry] = Field(default_factory=list)
    writer_family: str | None = None
    deterministic_only: bool = False


class CitationVerifyOutput(MeridianModel):
    passed: bool
    sentence_checks: list[SentenceCitationCheck] = Field(default_factory=list)
    blocking_failures: list[str] = Field(default_factory=list)
    checked_claims: int = 0
    failed_sentences: list[int] = Field(default_factory=list)
    missing_citations_for: list[UUID] = Field(default_factory=list)
