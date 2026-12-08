"""The result of extracting text from a fetched page. All fields are UNTRUSTED page content."""

from __future__ import annotations

from pydantic import AwareDatetime, Field

from meridian.schemas import ExtractionMethod, MeridianModel


class ExtractedPage(MeridianModel):
    text: str = Field(
        min_length=1
    )  # canonical normalised text (core.textutil.normalize_document_text)
    title: str | None = None
    author: str | None = None
    published_at: AwareDatetime | None = None  # UTC; HTML metadata usually gives the day only
    language: str | None = None
    site_name: str | None = None
    description: str | None = None
    headline: str | None = None  # the visible <h1> headline, if one was identified
    headline_added: bool = False  # True when the extractor had dropped it and it was restored
    method: ExtractionMethod
    quality: float = Field(ge=0.0, le=1.0)  # heuristic: word count against ``good_words``
    words: int = Field(ge=0)
    truncated: bool = False
    warnings: tuple[str, ...] = ()
    # How decisions were made (headline candidates and why each was kept or skipped). For humans
    # debugging extraction; not stored in snapshots.
    diagnostics: tuple[str, ...] = ()
