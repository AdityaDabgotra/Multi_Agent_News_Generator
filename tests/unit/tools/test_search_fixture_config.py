# ruff: noqa: E501  (compact data tables in this test module)
"""Query/response types, record and replay, configuration and the provider factory."""

from __future__ import annotations

import asyncio
import json
from datetime import UTC, date, datetime
from pathlib import Path

import pytest
from pydantic import ValidationError

from meridian.core.clock import FixedClock
from meridian.core.errors import ConfigError
from meridian.tools.search import (
    FixtureProvider,
    RecordingProvider,
    SearchConfig,
    SearchError,
    SearchHit,
    SearchQuery,
    SearchResponse,
    SearxngProvider,
    build_provider,
    load_search_config,
    query_key,
)

REPO = Path(__file__).resolve().parents[3]
NOW = datetime(2026, 12, 4, 12, 0, tzinfo=UTC)


def make_response(query: SearchQuery, provider: str = "fake") -> SearchResponse:
    hit = SearchHit(rank=1, url="https://a.example/x", title="T", snippet="S", domain="a.example",
                    engines=("e",), published_at=NOW, score=1.5)  # fmt: skip
    return SearchResponse(provider=provider, query=query, hits=(hit,), total_reported=9, retrieved_at=NOW,
                          warnings=("w",), dropped={"duplicate": 2})  # fmt: skip


class Fake:
    name = "fake"

    def __init__(self) -> None:
        self.calls = 0

    async def search(self, query: SearchQuery) -> SearchResponse:
        self.calls += 1
        return make_response(query)


# ---------------------------------------------------------------- types


@pytest.mark.parametrize(
    "bad",
    [
        {"text": ""}, {"text": "   "}, {"text": "x" * 401}, {"text": "q", "max_results": 0},
        {"text": "q", "max_results": 51}, {"text": "q", "page": 0}, {"text": "q", "language": "english"},
        {"text": "q", "time_range": "week"}, {"text": "q", "unknown": 1}, {"text": "q", "date_to": "soon"},
    ],
)  # fmt: skip
def test_invalid_queries_are_rejected(bad: dict[str, object]) -> None:
    with pytest.raises(ValidationError):
        SearchQuery.model_validate(bad)


def test_valid_query_defaults_and_languages() -> None:
    query = SearchQuery(text="rate rise", language="en-US", date_to=date(2026, 1, 1))
    assert query.max_results == 10 and query.page == 1 and query.time_range is None
    assert SearchQuery(text="q", language="de").language == "de"


# ---------------------------------------------------------------- record and replay


def test_recording_then_replaying_returns_the_same_responses(tmp_path: Path) -> None:
    path = tmp_path / "cache" / "run1.jsonl"
    inner = Fake()
    recorder = RecordingProvider(inner, path, FixedClock(NOW))
    q1, q2 = SearchQuery(text="First query"), SearchQuery(text="second", max_results=3)
    recorded = [asyncio.run(recorder.search(q)) for q in (q1, q2)]
    assert recorder.name == "fake" and inner.calls == 2
    lines = path.read_text(encoding="utf-8").splitlines()
    assert len(lines) == 2
    record = json.loads(lines[0])
    assert record["captured_at"] == NOW.isoformat() and record["provider"] == "fake"
    assert record["key"] == query_key(q1)
    replay = FixtureProvider(path)
    assert replay.name == "fixture"
    assert [asyncio.run(replay.search(q)) for q in (q1, q2)] == recorded
    assert replay.captured_at[query_key(q1)] == NOW


def test_recording_appends_across_runs(tmp_path: Path) -> None:
    path = tmp_path / "r.jsonl"
    for text in ("one", "two"):
        asyncio.run(RecordingProvider(Fake(), path, FixedClock(NOW)).search(SearchQuery(text=text)))
    assert len(path.read_text(encoding="utf-8").splitlines()) == 2
    replay = FixtureProvider(path)
    assert asyncio.run(replay.search(SearchQuery(text="two"))).provider == "fake"


def test_query_key_ignores_case_and_whitespace_but_not_options() -> None:
    base = query_key(SearchQuery(text="Rate  Rise"))
    assert base == query_key(SearchQuery(text="rate rise"))
    assert base == query_key(SearchQuery(text=" RATE\trise "))
    assert base != query_key(SearchQuery(text="rate rise", max_results=5))
    assert base != query_key(SearchQuery(text="rate rise", date_to=date(2026, 1, 1)))
    assert base != query_key(SearchQuery(text="rate rise", page=2))


def test_replay_of_an_unrecorded_query_is_an_error_never_an_invented_answer(tmp_path: Path) -> None:
    path = tmp_path / "r.jsonl"
    asyncio.run(RecordingProvider(Fake(), path, FixedClock(NOW)).search(SearchQuery(text="known")))
    with pytest.raises(SearchError) as caught:
        asyncio.run(FixtureProvider(path).search(SearchQuery(text="unknown")))
    assert caught.value.code == "search_fixture_miss" and not caught.value.retryable


@pytest.mark.parametrize(
    "content",
    ["not json\n", '{"key": "k"}\n', '{"key": "k", "response": {}, "captured_at": "x"}\n'],
)
def test_corrupt_fixture_files_name_the_bad_line(tmp_path: Path, content: str) -> None:
    path = tmp_path / "bad.jsonl"
    path.write_text(content, encoding="utf-8")
    with pytest.raises(SearchError, match=r"bad\.jsonl:1"):
        FixtureProvider(path)


def test_missing_fixture_file_and_blank_lines(tmp_path: Path) -> None:
    with pytest.raises(SearchError):
        FixtureProvider(tmp_path / "missing.jsonl")
    path = tmp_path / "r.jsonl"
    asyncio.run(RecordingProvider(Fake(), path, FixedClock(NOW)).search(SearchQuery(text="q")))
    path.write_text("\n" + path.read_text(encoding="utf-8") + "\n\n", encoding="utf-8")
    assert asyncio.run(FixtureProvider(path).search(SearchQuery(text="q"))).hits


# ---------------------------------------------------------------- configuration


def test_default_config_is_valid() -> None:
    config = SearchConfig()
    assert config.provider == "searxng" and config.base_url == "http://localhost:8080"
    assert not config.exclude_fact_check and config.unknown_date_policy == "keep"


def test_shipped_tools_yaml_search_section_equals_the_defaults() -> None:
    assert load_search_config(REPO / "config" / "tools.yaml") == SearchConfig()


@pytest.mark.parametrize(
    "bad",
    [
        {"unknown_key": 1}, {"provider": "google"}, {"base_url": "ftp://x.example"},
        {"base_url": "localhost:8080"}, {"base_url": "http://user:pw@x.example"},
        {"base_url": "http://x.example/?q=1"}, {"base_url": "http://x.example/#f"},
        {"timeout_s": 0}, {"max_response_bytes": 10}, {"max_per_domain": 0},
        {"unknown_date_policy": "guess"}, {"user_agent": "Bot\r\nX: 1"}, {"min_interval_s": -1},
    ],
)  # fmt: skip
def test_invalid_search_config_is_rejected(bad: dict[str, object]) -> None:
    with pytest.raises(ValidationError):
        SearchConfig.model_validate(bad)


def test_base_url_is_normalised_and_may_be_a_local_address() -> None:
    assert SearchConfig(base_url=" http://127.0.0.1:8888/ ").base_url == "http://127.0.0.1:8888"
    assert SearchConfig(base_url="https://s.example.org/sx/").base_url == "https://s.example.org/sx"


def test_result_policy_reflects_the_configuration_and_the_query_cutoff() -> None:
    config = SearchConfig(
        blocked_domains=("x.example",),
        exclude_fact_check=True,
        max_per_domain=2,
        unknown_date_policy="drop",
    )
    policy = config.result_policy(date(2026, 1, 2))
    assert (policy.blocked_domains, policy.exclude_fact_check, policy.max_per_domain) == (
        ("x.example",),
        True,
        2,
    )
    assert policy.unknown_date_policy == "drop" and policy.date_to == date(2026, 1, 2)
    assert config.result_policy(None).date_to is None


def test_load_search_config_reports_problems_as_config_errors(tmp_path: Path) -> None:
    with pytest.raises(ConfigError):
        load_search_config(tmp_path / "missing.yaml")
    unknown = tmp_path / "u.yaml"
    unknown.write_text("search:\n  base_ulr: http://x\n", encoding="utf-8")
    with pytest.raises(ConfigError, match="base_ulr"):
        load_search_config(unknown)
    shape = tmp_path / "s.yaml"
    shape.write_text("- a\n", encoding="utf-8")
    with pytest.raises(ConfigError):
        load_search_config(shape)
    empty = tmp_path / "e.yaml"
    empty.write_text("", encoding="utf-8")
    assert load_search_config(empty) == SearchConfig()


# ---------------------------------------------------------------- factory


def test_factory_builds_the_configured_provider(tmp_path: Path) -> None:
    assert isinstance(build_provider(SearchConfig()), SearxngProvider)
    path = tmp_path / "r.jsonl"
    path.write_text("", encoding="utf-8")
    assert isinstance(
        build_provider(SearchConfig(provider="fixture", fixture_path=str(path))), FixtureProvider
    )
    with pytest.raises(SearchError, match="fixture_path"):
        build_provider(SearchConfig(provider="fixture"))
