"""Search data types.

Everything a search engine returns (titles, snippets, URLs, dates) is UNTRUSTED text from the
internet. It is length-limited and cleaned here, but it stays data: it must reach a model only
through the ``untrusted()`` prompt helper, and a URL from a result must go through the Fetch
Gateway like any other URL.
"""

from __future__ import annotations

from datetime import date, datetime
from typing import Literal

from pydantic import Field, field_validator

from meridian.schemas import MeridianModel

TimeRange = Literal["day", "month", "year"]

MAX_QUERY_CHARS = 400
MAX_TITLE_CHARS = 300
MAX_SNIPPET_CHARS = 1000


class SearchQuery(MeridianModel):
    """What to search for. ``date_to`` is a leakage cut-off enforced by Meridian itself."""

    text: str = Field(min_length=1, max_length=MAX_QUERY_CHARS)
    max_results: int = Field(default=10, ge=1, le=50)
    page: int = Field(default=1, ge=1, le=10)
    language: str | None = Field(default=None, pattern=r"^[A-Za-z]{2,3}([-_][A-Za-z0-9]{2,8})?$")
    time_range: TimeRange | None = None  # relative to now (provider-side, where supported)
    date_to: date | None = None  # drop results published after this day (client-side)

    @field_validator("text")
    @classmethod
    def _not_blank(cls, value: str) -> str:
        if not value.strip():
            raise ValueError("query text must not be blank")
        return value


class SearchHit(MeridianModel):
    """One cleaned, validated search result."""

    rank: int = Field(ge=1)  # 1-based position after cleaning and de-duplication
    url: str  # canonical, passed the static SSRF policy
    title: str
    snippet: str
    domain: str
    engines: tuple[str, ...] = ()
    published_at: datetime | None = None  # timezone-aware UTC; None when the engine gave none
    score: float | None = None


class SearchResponse(MeridianModel):
    provider: str
    query: SearchQuery
    hits: tuple[SearchHit, ...]
    total_reported: int | None = None  # the engine's own estimate, if any
    retrieved_at: datetime
    warnings: tuple[str, ...] = ()
    dropped: dict[str, int] = Field(default_factory=dict)  # reason -> count
