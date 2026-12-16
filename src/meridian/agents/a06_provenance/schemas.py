"""Schemas for A06 Provenance Analyst."""

from __future__ import annotations

from datetime import datetime
from typing import Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field

from meridian.schemas import MeridianModel

AttributionRelation = Literal["named_source", "document", "agency", "anonymous", "unclear"]


class RawAttributionItem(BaseModel):
    model_config = ConfigDict(extra="ignore")

    phrase: str = ""
    attributed_to: str = ""
    relation: AttributionRelation = "unclear"


class RawAttributionReply(BaseModel):
    """LLM-facing schema for attribution_extract@1."""

    model_config = ConfigDict(extra="ignore")

    attributions: list[RawAttributionItem] = Field(default_factory=list)


class VerifiedAttribution(MeridianModel):
    doc_id: UUID
    phrase: str = Field(min_length=1, max_length=600)
    attributed_to: str = Field(min_length=1, max_length=200)
    relation: AttributionRelation
    span_start: int = Field(ge=0)
    span_end: int = Field(gt=0)


class ProvenanceDocInput(MeridianModel):
    doc_id: UUID
    text: str
    domain: str = ""
    published_at: datetime | None = None
    ownership_group: str | None = None
    is_primary_record: bool = False
    quotes: list[str] = Field(default_factory=list)


class ProvenanceInput(MeridianModel):
    documents: list[ProvenanceDocInput] = Field(default_factory=list)
    is_speech_claim: bool = False
    deterministic_only: bool = False
    shingle_size: int = Field(default=5, ge=1, le=12)
    reuse_threshold: float = Field(default=0.4, gt=0.0, le=1.0)
    merge_shared_ownership: bool = True


class ProvenanceGroup(MeridianModel):
    group_id: UUID
    doc_ids: list[UUID]
    root_doc_id: UUID
    ownership_merged: bool = False
    circular_sourcing: bool = False
    shared_attributions: list[str] = Field(default_factory=list)


class ProvenanceOutput(MeridianModel):
    groups: list[ProvenanceGroup] = Field(default_factory=list)
    doc_to_group: dict[UUID, UUID] = Field(default_factory=dict)
    attributions: list[VerifiedAttribution] = Field(default_factory=list)
    circular_group_ids: list[UUID] = Field(default_factory=list)
    attribution_source: Literal["llm+rules", "rules_only"] = "rules_only"
