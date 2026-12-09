"""The try_search command-line tool (fake SearXNG server)."""

from __future__ import annotations

import io
import json
from datetime import UTC, datetime
from pathlib import Path

import httpx

from meridian.cli import try_search
from meridian.core.clock import FixedClock

PAYLOAD = json.loads(
    (
        Path(__file__).resolve().parents[2]
        / "fixtures"
        / "search"
        / "synthetic_searxng_response.json"
    ).read_text(encoding="utf-8")
)
CLOCK = FixedClock(datetime(2026, 12, 4, 12, 0, tzinfo=UTC))


def run(
    argv: list[str], status: int = 200, tmp: Path | None = None
) -> tuple[int, str, list[httpx.Request]]:
    seen: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        return httpx.Response(status, json=PAYLOAD)

    out = io.StringIO()
    config = ["--config", str((tmp or Path(".")) / "none.yaml")]
    code = try_search.main(
        [*argv, *config], out=out, transport=httpx.MockTransport(handler), clock=CLOCK
    )
    return code, out.getvalue(), seen


def test_search_prints_cleaned_results_with_drops_and_warnings(tmp_path: Path) -> None:
    code, text, seen = run(
        ["northern reserve bank rate rise", "--base-url", "http://127.0.0.1:8888"], tmp=tmp_path
    )
    assert code == 0 and seen[0].url.port == 8888
    assert "Provider: searxng" in text and "Results: 5 (engine reports about 1840)" in text
    assert " 1. [example-news.com] Northern Reserve Bank raises rates by 25 basis points" in text
    assert "https://www.example-news.com/2026/11/28/rate-rise/" in text and "utm_" not in text
    assert "published: 2026-11-28   engines: duckduckgo, bing, brave" in text
    assert "169.254.169.254" not in text and "javascript:" not in text
    assert "Dropped: duplicate=1, unsafe_or_invalid_url=3" in text
    assert "Warning: engine brave unresponsive: timeout" in text


def test_leakage_options_are_applied(tmp_path: Path) -> None:
    code, text, seen = run(
        [
            "rate rise",
            "--date-to",
            "2026-11-30",
            "--exclude-fact-check",
            "--time-range",
            "month",
            "--language",
            "en",
        ],
        tmp=tmp_path,
    )
    assert code == 0 and "snopes.com" not in text and "blog.example.net" not in text
    assert "blocked_domain=1" in text and "published_after_cutoff=1" in text
    params = dict(seen[0].url.params)
    assert (
        params["time_range"] == "month" and params["language"] == "en" and "date_to" not in params
    )


def test_record_then_replay_offline(tmp_path: Path) -> None:
    cache = tmp_path / "cache.jsonl"
    code, text, _ = run(["rate rise", "--record", str(cache)], tmp=tmp_path)
    assert (
        code == 0
        and f"Recorded to {cache}" in text
        and len(cache.read_text(encoding="utf-8").splitlines()) == 1
    )
    out = io.StringIO()
    code2 = try_search.main(
        ["rate rise", "--fixture", str(cache), "--config", str(tmp_path / "none.yaml")], out=out
    )
    assert (
        code2 == 0
        and "Provider: searxng" in out.getvalue()
        and "example-news.com" in out.getvalue()
    )
    miss = io.StringIO()
    assert (
        try_search.main(
            ["other", "--fixture", str(cache), "--config", str(tmp_path / "none.yaml")], out=miss
        )
        == 1
    )
    assert "search_fixture_miss" in miss.getvalue()


def test_search_errors_are_explained_with_exit_code_1(tmp_path: Path) -> None:
    code, text, _ = run(["rate rise"], status=403, tmp=tmp_path)
    assert (
        code == 1 and "Search failed: search_format_disabled" in text and "search.formats" in text
    )
    assert "retryable: False" in text


def test_bad_options_and_config_are_exit_code_2(tmp_path: Path) -> None:
    assert run(["x", "--date-to", "tomorrow"], tmp=tmp_path)[0] == 2
    assert run(["x", "--max-results", "500"], tmp=tmp_path)[0] == 2
    code, text, _ = run(["x", "--base-url", "ftp://nope"], tmp=tmp_path)
    assert code == 2 and "Configuration problem" in text
    broken = tmp_path / "tools.yaml"
    broken.write_text("search:\n  max_per_domian: 1\n", encoding="utf-8")
    out = io.StringIO()
    assert try_search.main(["x", "--config", str(broken)], out=out) == 2


def test_fixture_provider_without_a_file_is_reported() -> None:
    out = io.StringIO()
    code = try_search.main(
        ["x", "--provider", "fixture", "--config", "does-not-exist.yaml"], out=out
    )
    assert code == 1 and "fixture_path" in out.getvalue()


# --- Step 5.5a: the Tavily provider through the command line (fake server, SYNTHETIC payload) ---


def test_tavily_provider_prints_results_and_never_prints_the_key(
    monkeypatch, tmp_path: Path
) -> None:  # type: ignore[no-untyped-def]
    monkeypatch.setenv("TAVILY_API_KEY", "tvly-SECRET-KEY-123")
    seen: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        return httpx.Response(
            200,
            json={
                "results": [
                    {
                        "url": "https://www.example-news.com/a",
                        "title": "Rates rise",
                        "content": "The bank raised rates.",
                        "score": 0.9,
                        "published_date": "2026-11-28",
                    }
                ]
            },
        )

    out = io.StringIO()
    code = try_search.main(
        [
            "northern reserve bank rate rise",
            "--provider",
            "tavily",
            "--config",
            str(tmp_path / "none.yaml"),
        ],
        out=out,
        transport=httpx.MockTransport(handler),
        clock=CLOCK,
    )
    text = out.getvalue()
    assert code == 0 and "Rates rise" in text and "tavily" in text
    assert "tvly-SECRET-KEY-123" not in text and seen[0].url.host == "api.tavily.com"


def test_tavily_without_a_key_is_a_clear_failure(monkeypatch, tmp_path: Path) -> None:  # type: ignore[no-untyped-def]
    monkeypatch.delenv("TAVILY_API_KEY", raising=False)
    out = io.StringIO()
    code = try_search.main(
        ["some query here", "--provider", "tavily", "--config", str(tmp_path / "none.yaml")],
        out=out,
    )
    assert code == 1 and "search_auth" in out.getvalue() and "TAVILY_API_KEY" in out.getvalue()


def test_tavily_topic_news_is_sent_when_asked(monkeypatch, tmp_path: Path) -> None:  # type: ignore[no-untyped-def]
    monkeypatch.setenv("TAVILY_API_KEY", "tvly-SECRET-KEY-123")
    bodies: list[dict[str, object]] = []

    def handler(request: httpx.Request) -> httpx.Response:
        bodies.append(__import__("json").loads(request.content))
        return httpx.Response(200, json={"results": []})

    code = try_search.main(
        [
            "some news query",
            "--provider",
            "tavily",
            "--tavily-topic",
            "news",
            "--config",
            str(tmp_path / "none.yaml"),
        ],
        out=io.StringIO(),
        transport=httpx.MockTransport(handler),
        clock=CLOCK,
    )
    assert code == 0 and bodies[0]["topic"] == "news"
