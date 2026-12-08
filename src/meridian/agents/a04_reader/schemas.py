"""Input/output models for the passage reader (quarantined half of A04)."""

from __future__ import annotations

from typing import Self
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, model_validator

from meridian.core.textutil import sha256_hex
from meridian.schemas import MeridianModel

MAX_PASSAGE_CHARS = 600  # the Evidence schema allows at most 600 characters per excerpt


class ReaderReply(BaseModel):
    """What the model returns. Extra keys are ignored; entries that are not text are rejected."""

    model_config = ConfigDict(extra="ignore")

    passages: list[str] = Field(default_factory=list, max_length=20)


class ReaderInput(MeridianModel):
    """One stored document and one question. ``text`` must be the snapshot text it claims to be."""

    snapshot_id: UUID
    text_sha256: str = Field(pattern=r"^[0-9a-f]{64}$")
    text: str = Field(min_length=1)
    source_url: str | None = None
    question: str = Field(min_length=3, max_length=600)
    max_passages: int = Field(default=3, ge=1, le=10)
    max_chunk_chars: int = Field(default=12_000, ge=1_000, le=60_000)
    max_chunks: int = Field(default=4, ge=1, le=20)
    prompt_version: int | None = Field(default=None, ge=1)

    @model_validator(mode="after")
    def _text_matches_its_hash(self) -> Self:
        if sha256_hex(self.text) != self.text_sha256:
            raise ValueError("text does not match text_sha256 (tampered or the wrong snapshot)")
        return self


class CandidatePassage(MeridianModel):
    """A passage that exists verbatim in the document: ``text == document[start:end]``."""

    start: int = Field(ge=0)
    end: int = Field(ge=1)
    text: str
    relevance: float = Field(ge=0, le=1)  # word overlap with the question; a ranking aid only

    @model_validator(mode="after")
    def _span(self) -> Self:
        if self.end <= self.start or len(self.text) != self.end - self.start:
            raise ValueError("passage span and text length disagree")
        return self


class DroppedPassage(MeridianModel):
    reason: str
    text: str  # clipped model text, for debugging only


class ReaderOutput(MeridianModel):
    passages: list[CandidatePassage] = Field(default_factory=list)
    dropped: dict[str, int] = Field(default_factory=dict)
    dropped_details: list[DroppedPassage] = Field(default_factory=list)
    chunks_total: int = 0
    chunks_read: int = 0  # chunks beyond ``max_chunks`` are not read (the document is long)
