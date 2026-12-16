"""Schemas for A15 Editorial Gate."""

from __future__ import annotations

from datetime import datetime
from typing import Literal
from uuid import UUID

from pydantic import AwareDatetime, Field

from meridian.agents.a12_writer.schemas import LedgerEntry
from meridian.agents.a13_neutrality.schemas import NeutralityAuditOutput, NeutralityIssue
from meridian.agents.a14_citation_verifier.schemas import CitationVerifyOutput
from meridian.schemas import GeneratedArticle, MeridianModel

GateDecision = Literal["approved", "pending_human", "revise", "rejected"]
HumanDecision = Literal["approve", "reject", "revise"]


class ReviewerPacket(MeridianModel):
    packet_id: UUID
    article_id: UUID
    version: int
    headline: str
    reasons_for_review: list[str] = Field(default_factory=list)
    citation_failures: list[str] = Field(default_factory=list)
    neutrality_issues: list[NeutralityIssue] = Field(default_factory=list)
    evidence_urls: list[str] = Field(default_factory=list)
    high_impact_claim_ids: list[UUID] = Field(default_factory=list)
    summary: str
    created_at: AwareDatetime


class GateRecord(MeridianModel):
    decision: GateDecision
    article: GeneratedArticle
    packet: ReviewerPacket | None = None
    reasons: list[str] = Field(default_factory=list)
    revision_instructions: list[str] = Field(default_factory=list)
    reviewed_by: str | None = None
    reviewed_at: datetime | None = None
    review_note: str | None = None


class EditorialGateInput(MeridianModel):
    article: GeneratedArticle
    ledger: list[LedgerEntry] = Field(default_factory=list)
    citation_audit: CitationVerifyOutput
    neutrality_audit: NeutralityAuditOutput | None = None
    publish_requires_human: bool = True
    mentions_private_person: bool = False
    revision_count: int = Field(default=0, ge=0)
    max_revisions: int = Field(default=2, ge=0, le=5)
    max_high_neutrality_issues: int = Field(default=0, ge=0)
    require_neutrality_audit: bool = True


class EditorialGateOutput(MeridianModel):
    record: GateRecord
