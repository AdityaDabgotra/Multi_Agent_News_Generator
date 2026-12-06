"""Snapshot metadata: the pinned, hashed text that evidence quotes are verified against.

A snapshot is the NORMALISED extracted text of one fetched page (plus, optionally, the raw bytes),
stored content-addressed by SHA-256. Evidence rows reference ``text_ref`` and ``text_sha256``; a
quote is valid only if it occurs verbatim in the stored text whose hash matches
(blueprint section 5.3, FR-EVD-02). The text itself lives in a snapshot store, not in this model.
"""

from __future__ import annotations

from typing import Literal, Self
from uuid import UUID

from pydantic import AwareDatetime, Field, model_validator

from meridian.schemas.common import MeridianModel, Trust

SHA256_PATTERN = r"^[0-9a-f]{64}$"
ExtractionMethod = Literal["trafilatura", "plain_text"]


class Snapshot(MeridianModel):
    snapshot_id: UUID  # deterministic from (url, text_sha256): same page + same text = same id
    url: str  # the URL that was requested
    final_url: str  # after redirects
    retrieved_at: AwareDatetime
    http_status: int | None = Field(default=None, ge=100, le=599)
    content_type: str | None = None

    text_sha256: str = Field(pattern=SHA256_PATTERN)
    text_chars: int = Field(ge=1)
    text_ref: str  # object-store key, e.g. text/ab/cd/<sha256>.txt
    raw_sha256: str | None = Field(default=None, pattern=SHA256_PATTERN)
    raw_ref: str | None = None
    raw_bytes: int | None = Field(default=None, ge=0)

    title: str | None = None
    author: str | None = None
    published_at: AwareDatetime | None = None
    language: str | None = None
    extraction_method: ExtractionMethod
    extraction_quality: float = Field(ge=0.0, le=1.0)

    tool: str  # which tool chain produced it, e.g. "fetch_gateway+trafilatura"
    query: str | None = None  # the search query that led here, if any
    trust: Trust = Trust.UNTRUSTED  # page content is always untrusted data

    @model_validator(mode="after")
    def _raw_fields_go_together(self) -> Self:
        raw_fields = (self.raw_sha256, self.raw_ref, self.raw_bytes)
        if any(v is not None for v in raw_fields) and any(v is None for v in raw_fields):
            raise ValueError("raw_sha256, raw_ref and raw_bytes must be set together")
        return self
