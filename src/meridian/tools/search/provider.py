"""The search provider interface."""

from __future__ import annotations

from typing import Protocol

from meridian.tools.search.types import SearchQuery, SearchResponse


class SearchProvider(Protocol):
    """Anything that can answer a ``SearchQuery``. Implementations must clean their output with
    ``process_hits`` so callers always receive validated, de-duplicated, leakage-filtered hits."""

    name: str

    async def search(self, query: SearchQuery) -> SearchResponse: ...
