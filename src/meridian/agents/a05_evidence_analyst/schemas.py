"""Input/output models for A05 (evidence analyst)."""

from __future__ import annotations

from datetime import date
from typing import Literal, Self
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, model_validator

from meridian.core.textutil import sha256_hex
from meridian.schemas import (
    Claim,
    Directness,
    Evidence,
    MeridianModel,
    Snapshot,
    SourceType,
    Stance,
)

MAX_QUOTE_CHARS = 400  # in the prompt; the Evidence schema itself allows 600
MAX_PASSAGE_CHARS_IN = 2_000


class FactCheck(BaseModel):
    """One fact asserted by the claim and what the passage says about it (evidence_stance@3)."""

    model_config = ConfigDict(extra="ignore")

    fact: str = Field(default="", max_length=400)
    status: Literal["found", "contradicted", "absent"]


class StanceReply(BaseModel):
    """Model output for one passage. Extra keys are ignored."""

    model_config = ConfigDict(extra="ignore")

    stance: Stance
    quote: str = ""
    directness: Directness = Directness.INDIRECT
    attributed_to: str | None = None
    event_date: str | None = None
    scope_differences: list[str] = Field(default_factory=list, max_length=20)
    facts: list[FactCheck] = Field(default_factory=list, max_length=12)


class ContextReply(BaseModel):
    model_config = ConfigDict(extra="ignore")

    addresses_claim: bool = True  # absent in context_check@1 replies
    changes_meaning: bool
    reason: str = ""
    revised_stance: Stance


class PassageRef(MeridianModel):
    """A passage already known to exist in the document (``document[start:end]``)."""

    start: int = Field(ge=0)
    end: int = Field(ge=1)


class EvidenceAnalysisInput(MeridianModel):
    claim: Claim
    snapshot: Snapshot
    text: str = Field(min_length=1)  # the snapshot text, loaded from the (integrity-checked) store
    passages: list[PassageRef] = Field(min_length=1, max_length=10)
    source_id: UUID
    publisher: str = Field(min_length=1, max_length=200)
    source_type: SourceType
    article_id: UUID | None = None
    check_context: bool = True
    context_window_chars: int = Field(default=300, ge=0, le=1_000)
    stance_prompt_version: int | None = Field(default=None, ge=1)
    context_prompt_version: int | None = Field(default=None, ge=1)

    @model_validator(mode="after")
    def _consistent(self) -> Self:
        if sha256_hex(self.text) != self.snapshot.text_sha256:
            raise ValueError(
                "text does not match snapshot.text_sha256 (tampered or wrong snapshot)"
            )
        for passage in self.passages:
            if passage.end > len(self.text) or passage.end <= passage.start:
                raise ValueError("a passage lies outside the document")
            if passage.end - passage.start > MAX_PASSAGE_CHARS_IN:
                raise ValueError(f"a passage is longer than {MAX_PASSAGE_CHARS_IN} characters")
        return self


class AnalyzedPassage(MeridianModel):
    start: int
    end: int
    outcome: Literal["accepted", "irrelevant", "rejected"]
    reason: str | None = None  # why it was rejected
    model_stance: Stance | None = None  # what the model first said
    final_stance: Stance | None = None  # after the context check and the code guards
    context_checked: bool = False
    evidence: Evidence | None = None
    attributed_to: str | None = None
    event_date: date | None = None
    scope_differences: list[str] = Field(default_factory=list)
    notes: list[str] = Field(default_factory=list)  # every downgrade and why
    facts: list[FactCheck] = Field(default_factory=list)  # evidence_stance@3 checklist
    model_quote: str = ""  # clipped; kept for debugging only


class EvidenceAnalysisOutput(MeridianModel):
    items: list[AnalyzedPassage]
    evidence: list[Evidence]  # the accepted ones, in passage order
    counts: dict[str, int] = Field(default_factory=dict)  # outcome or rejection reason -> count
