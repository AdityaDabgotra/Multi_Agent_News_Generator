"""Saved searches and pages. SYNTHETIC data."""

import asyncio
from datetime import UTC, date, datetime
from pathlib import Path
from typing import Any

import pytest

from meridian.agents.a04_research import FetchedDocument, FetchFailed, SearchFailed, SearchItem
from meridian.cli.replay import ReplayCache, ReplayFetch, ReplaySearch, lasting
from meridian.evidence import build_snapshot

NOW = datetime(2026, 12, 14, tzinfo=UTC)
URL = "https://a.example/x"


class Web:
    def __init__(self, failure: Exception | None = None) -> None:
        self.failure, self.calls = failure, 0

    async def search(self, query: str, *, max_results: int, date_to: date | None) -> list[Any]:
        self.calls += 1
        if self.failure:
            raise self.failure
        return [SearchItem(url=URL, title="T", snippet="S", published_at=NOW)]

    async def fetch(self, url: str) -> FetchedDocument:
        self.calls += 1
        if self.failure:
            raise self.failure
        snapshot, text = build_snapshot(
            url=url, final_url=url, retrieved_at=NOW, text="Ünïcode page text. " * 5,
            extraction_method="trafilatura", extraction_quality=1.0, tool="test",
            published_at=NOW,
        )  # fmt: skip
        return FetchedDocument(snapshot=snapshot, text=text)


def test_a_second_run_gets_the_same_answers_without_the_web(tmp_path: Path) -> None:
    async def go(web: Web) -> tuple[Any, Any, str]:
        cache = ReplayCache(tmp_path)
        found = await ReplaySearch(web, cache, "p", "news").search(
            "q", max_results=5, date_to=date(2026, 12, 7)
        )
        page = await ReplayFetch(web, cache).fetch(URL)
        return found, page, cache.summary()

    first, later = Web(), Web()
    a = asyncio.run(go(first))
    b = asyncio.run(go(later))
    assert a[:2] == b[:2] and first.calls == 2 and later.calls == 0
    assert "searches 1 reused, 0 new; pages 1 reused" in b[2]


def test_a_different_topic_or_date_is_a_different_search(tmp_path: Path) -> None:
    web, cache = Web(), ReplayCache(tmp_path)

    async def go() -> None:
        for topic, day in (("news", None), ("general", None), ("news", date(2026, 1, 1))):
            await ReplaySearch(web, cache, "p", topic).search("q", max_results=5, date_to=day)

    asyncio.run(go())
    assert web.calls == 3


def test_a_changed_page_file_is_not_trusted(tmp_path: Path) -> None:
    web = Web()
    fetch = ReplayFetch(web, ReplayCache(tmp_path))
    asyncio.run(fetch.fetch(URL))
    saved = next((tmp_path / "fetch").glob("*.json"))
    saved.write_text(saved.read_text(encoding="utf-8").replace("page text", "PAGE TEXT"), "utf-8")
    asyncio.run(fetch.fetch(URL))
    assert web.calls == 2


@pytest.mark.parametrize(
    ("code", "detail", "keep"),
    [
        ("http_error", "answered HTTP 403", True),
        ("robots_disallowed", "robots.txt disallows", True),
        ("http_error", "answered HTTP 429", False),
        ("http_error", "answered HTTP 503", False),
        ("connect_failed", "could not connect", False),
        ("dns_failed", "cannot resolve", False),
    ],
)
def test_only_lasting_failures_are_remembered(
    tmp_path: Path, code: str, detail: str, keep: bool
) -> None:
    failure = FetchFailed(code, detail)
    assert lasting(failure) is keep
    web = Web(failure)
    fetch = ReplayFetch(web, ReplayCache(tmp_path))
    for _ in range(2):
        with pytest.raises(FetchFailed) as caught:
            asyncio.run(fetch.fetch(URL))
        assert caught.value.code == code
    assert web.calls == (1 if keep else 2)


def test_a_failed_search_is_tried_again(tmp_path: Path) -> None:
    web = Web(SearchFailed("search_auth", "key refused"))
    search = ReplaySearch(web, ReplayCache(tmp_path), "p")
    for _ in range(2):
        with pytest.raises(SearchFailed):
            asyncio.run(search.search("q", max_results=5, date_to=None))
    assert web.calls == 2
