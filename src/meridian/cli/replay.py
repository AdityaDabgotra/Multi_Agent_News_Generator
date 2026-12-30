"""Save what the web returned, and give it back on the next run.

Two runs of the same claims can differ only because search results changed or a site refused a
page. With a cache folder, a query or address that was seen before is answered from disk, so a
difference between two runs comes from the code or the model (model answers still vary).

Saved: every successful search and page, and lasting failures (robots rules, HTTP 403/404, wrong
content type). Passing failures (timeouts, DNS, HTTP 429 and 5xx) and failed searches are not
saved, so a later run tries again. Delete the folder to see the web as it is now.
"""

from __future__ import annotations

import hashlib
import json
import re
import tempfile
from collections import Counter
from dataclasses import dataclass
from datetime import date, datetime
from pathlib import Path
from typing import Any

from meridian.agents.a04_research import (
    FetchedDocument,
    FetchFailed,
    FetchPort,
    SearchItem,
    SearchPort,
)
from meridian.evidence import sha256_text
from meridian.schemas import Snapshot

_PASSING_CODES = ("connect", "dns", "timeout", "network")
_PASSING_STATUS = re.compile(r"\bHTTP (?:406|408|425|429|5\d\d)\b")


def lasting(failure: FetchFailed) -> bool:
    """True if asking again soon would give the same refusal."""
    return not (
        failure.retryable
        or any(word in failure.code for word in _PASSING_CODES)
        or _PASSING_STATUS.search(failure.detail)
    )


@dataclass
class ReplayCache:
    root: Path

    def __post_init__(self) -> None:
        self.counts: Counter[str] = Counter()

    def _file(self, kind: str, key: list[Any]) -> Path:
        digest = hashlib.sha256(json.dumps(key).encode("utf-8")).hexdigest()
        return self.root / kind / f"{digest}.json"

    def read(self, kind: str, key: list[Any]) -> dict[str, Any] | None:
        """The saved entry, or None. A damaged file counts as not saved."""
        try:
            entry = json.loads(self._file(kind, key).read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return None
        return entry if isinstance(entry, dict) and entry.get("key") == key else None

    def write(self, kind: str, key: list[Any], entry: dict[str, Any]) -> None:
        target = self._file(kind, key)
        target.parent.mkdir(parents=True, exist_ok=True)
        # A fact-check and studio task can populate the same entry concurrently.
        with tempfile.TemporaryDirectory(dir=target.parent) as directory:
            partial = Path(directory) / target.name
            partial.write_text(json.dumps({"key": key, **entry}, ensure_ascii=False), "utf-8")
            partial.replace(target)

    def summary(self) -> str:
        c = self.counts
        return (
            f"Saved web data: searches {c['search_reused']} reused, {c['search_new']} new; "
            f"pages {c['fetch_reused']} reused, {c['fetch_new']} new."
        )


class ReplaySearch:
    def __init__(self, inner: SearchPort, cache: ReplayCache, *source: str) -> None:
        """``source`` names where results come from (provider, topic): they are kept apart."""
        self._inner = inner
        self._cache = cache
        self._source = list(source)

    async def search(
        self, query: str, *, max_results: int, date_to: date | None
    ) -> list[SearchItem]:
        key = [*self._source, query, max_results, date_to.isoformat() if date_to else None]
        saved = self._cache.read("search", key)
        if saved is not None:
            self._cache.counts["search_reused"] += 1
            return [
                SearchItem(
                    url=r["url"],
                    title=r["title"],
                    snippet=r["snippet"],
                    published_at=(
                        datetime.fromisoformat(r["published_at"]) if r["published_at"] else None
                    ),
                )
                for r in saved["results"]
            ]
        items = await self._inner.search(query, max_results=max_results, date_to=date_to)
        self._cache.counts["search_new"] += 1
        results = [
            {
                "url": i.url,
                "title": i.title,
                "snippet": i.snippet,
                "published_at": i.published_at.isoformat() if i.published_at else None,
            }
            for i in items
        ]
        self._cache.write("search", key, {"results": results})
        return items


class ReplayFetch:
    def __init__(self, inner: FetchPort, cache: ReplayCache) -> None:
        self._inner = inner
        self._cache = cache

    async def fetch(self, url: str) -> FetchedDocument:
        saved = self._cache.read("fetch", [url])
        if saved is not None:
            if "failed" in saved:
                self._cache.counts["fetch_reused"] += 1
                raise FetchFailed(saved["failed"]["code"], saved["failed"]["detail"])
            snapshot = Snapshot.model_validate_json(saved["snapshot"])
            if sha256_text(saved["text"]) == snapshot.text_sha256:  # else: fetch again
                self._cache.counts["fetch_reused"] += 1
                return FetchedDocument(snapshot=snapshot, text=saved["text"])
        self._cache.counts["fetch_new"] += 1
        try:
            document = await self._inner.fetch(url)
        except FetchFailed as exc:
            if lasting(exc):
                self._cache.write(
                    "fetch", [url], {"failed": {"code": exc.code, "detail": exc.detail}}
                )
            raise
        self._cache.write(
            "fetch",
            [url],
            {"snapshot": document.snapshot.model_dump_json(), "text": document.text},
        )
        return document
