"""What the research loop needs from the outside world (implemented elsewhere, injected).

The agents layer must not import tools or ingestion, so the loop talks to two small ports. The real
implementations (Tavily search, the Fetch Gateway plus snapshot store) live in the outer wiring
(a command-line script now, an application layer later); tests use fakes.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date, datetime
from typing import Protocol

from meridian.schemas import Snapshot


class PortFailure(Exception):
    """A port could not do its job. ``code`` is a short stable word; ``retryable`` says if a later
    attempt may work. The detail never contains secrets."""

    def __init__(self, code: str, detail: str, *, retryable: bool = False) -> None:
        super().__init__(f"{code}: {detail}")
        self.code = code
        self.detail = detail
        self.retryable = retryable


class SearchFailed(PortFailure):
    pass


class FetchFailed(PortFailure):
    pass


@dataclass(frozen=True)
class SearchItem:
    """One search result. Title and snippet are UNTRUSTED: the loop never shows them to a model."""

    url: str
    title: str
    snippet: str
    published_at: datetime | None = None


@dataclass(frozen=True)
class FetchedDocument:
    """A stored snapshot and its integrity-checked text."""

    snapshot: Snapshot
    text: str


class SearchPort(Protocol):
    async def search(
        self, query: str, *, max_results: int, date_to: date | None
    ) -> list[SearchItem]: ...


class FetchPort(Protocol):
    async def fetch(self, url: str) -> FetchedDocument: ...
