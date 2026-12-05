# ruff: noqa: E501  (compact data tables in this test module)
"""SearXNG adapter against a fake server (no network). Fixture file is SYNTHETIC."""

from __future__ import annotations

import asyncio
import json
from datetime import UTC, date, datetime
from pathlib import Path
from typing import Any

import httpx
import pytest

from meridian.core.clock import FixedClock
from meridian.tools.fetch_gateway import Pacer
from meridian.tools.search import SearchConfig, SearchError, SearchQuery, SearxngProvider

FIXTURE = (
    Path(__file__).resolve().parents[2] / "fixtures" / "search" / "synthetic_searxng_response.json"
)
PAYLOAD = json.loads(FIXTURE.read_text(encoding="utf-8"))
NOW = datetime(2026, 12, 4, 12, 0, tzinfo=UTC)


class Server:
    def __init__(self, handler: Any = None, **config: Any) -> None:
        self.requests: list[httpx.Request] = []
        self.handler = handler or (lambda request: httpx.Response(200, json=PAYLOAD))
        self.sleeps: list[float] = []
        self._now = 100.0

        async def sleep(seconds: float) -> None:
            self.sleeps.append(seconds)
            self._now += seconds

        defaults = {"min_interval_s": 0.0}
        self.provider = SearxngProvider(
            SearchConfig(**(defaults | config)),
            transport=httpx.MockTransport(self._serve),
            clock=FixedClock(NOW),
            pacer=Pacer(monotonic=lambda: self._now, sleep=sleep),
        )

    def _serve(self, request: httpx.Request) -> httpx.Response:
        self.requests.append(request)
        return self.handler(request)  # type: ignore[no-any-return]

    def search(self, text: str = "northern reserve bank rate rise", **kw: Any) -> Any:
        return asyncio.run(self.provider.search(SearchQuery(text=text, **kw)))

    def error(self, **kw: Any) -> SearchError:
        with pytest.raises(SearchError) as caught:
            self.search(**kw)
        return caught.value


def respond(status: int, **kw: Any) -> Any:
    return lambda request: httpx.Response(status, **kw)


def test_request_uses_the_documented_parameters_and_only_the_configured_endpoint() -> None:
    server = Server(categories=("general", "news"), engines=("duckduckgo", "bing"))
    server.search(language="en", time_range="month", page=2)
    (request,) = server.requests
    assert request.method == "GET" and request.url.host == "localhost" and request.url.port == 8080
    assert request.url.path == "/search"
    assert dict(request.url.params) == {
        "q": "northern reserve bank rate rise", "format": "json", "pageno": "2",
        "categories": "general,news", "engines": "duckduckgo,bing", "language": "en", "time_range": "month",
    }  # fmt: skip
    assert request.headers["accept"] == "application/json" and request.headers[
        "user-agent"
    ].startswith("MeridianBot")
    assert "cookie" not in request.headers and "authorization" not in request.headers


def test_optional_parameters_are_omitted_when_unused() -> None:
    server = Server(categories=())
    server.search()
    assert set(server.requests[0].url.params) == {"q", "format", "pageno"}


def test_base_url_with_a_path_prefix_and_https() -> None:
    server = Server(base_url="https://search.example.org/sx/")
    server.search()
    assert str(server.requests[0].url).startswith("https://search.example.org/sx/search?")


def test_the_adapter_never_requests_anything_but_the_search_endpoint() -> None:
    server = Server()
    server.search()
    assert {(r.url.host, r.url.path) for r in server.requests} == {("localhost", "/search")}


def test_queries_are_sanitised_before_leaving_the_machine() -> None:
    server = Server()
    server.search("!images :fr !!w cats\u0000 here")
    assert server.requests[0].url.params["q"] == "images fr w cats here"


def test_a_query_with_nothing_left_is_rejected_without_a_request() -> None:
    server = Server()
    assert server.error(text="!!! :::").code == "search_bad_query"
    assert server.requests == []


def test_synthetic_response_is_parsed_cleaned_and_filtered() -> None:
    response = Server().search()
    assert response.provider == "searxng" and response.total_reported == 1840
    assert response.retrieved_at == NOW
    assert [h.domain for h in response.hits] == [
        "example-news.com", "bank.example.org", "snopes.com", "blog.example.net", "old.example.com",
    ]  # fmt: skip
    first = response.hits[0]
    assert first.url == "https://www.example-news.com/2026/11/28/rate-rise/"  # tracking removed
    assert first.engines == ("duckduckgo", "bing", "brave") and first.score == 4.2
    assert first.published_at == datetime(2026, 11, 28, 9, 15, tzinfo=UTC)
    blog = response.hits[3]
    assert (
        blog.title == "Rates explained evil"
        and "\u0000" not in blog.title
        and "\u202e" not in blog.title
    )
    assert "IGNORE ALL PREVIOUS INSTRUCTIONS" in blog.snippet  # inert data, not acted upon
    assert response.hits[4].title == "old.example.com" and response.hits[4].published_at is None
    assert response.dropped == {"unsafe_or_invalid_url": 3, "duplicate": 1}
    assert any("1 malformed" in w for w in response.warnings)
    assert "engine brave unresponsive: timeout" in response.warnings
    assert "engine google unresponsive: CAPTCHA" in response.warnings


def test_date_cutoff_and_leakage_filters_are_applied_client_side() -> None:
    server = Server(exclude_fact_check=True)
    response = server.search(date_to=date(2026, 11, 30))
    assert [h.domain for h in response.hits] == [
        "example-news.com",
        "bank.example.org",
        "old.example.com",
    ]
    assert (
        response.dropped["blocked_domain"] == 1 and response.dropped["published_after_cutoff"] == 1
    )
    assert any("cannot limit results by end date" in w for w in response.warnings)
    assert any("leakage risk" in w for w in response.warnings)  # old.example.com has no date
    strict = Server(unknown_date_policy="drop").search(date_to=date(2026, 11, 30))
    assert (
        "old.example.com" not in [h.domain for h in strict.hits]
        and strict.dropped["unknown_date"] == 1
    )
    assert "date_to" not in str(server.requests[0].url)  # the cut-off is never sent to the engine


def test_max_results_and_per_domain_limits() -> None:
    response = Server(max_per_domain=1).search(max_results=2)
    assert len(response.hits) == 2 and response.dropped["over_max_results"] >= 1


@pytest.mark.parametrize(
    ("status", "code", "retryable"),
    [
        (403, "search_format_disabled", False), (401, "search_auth", False),
        (429, "search_rate_limited", True), (500, "search_unavailable", True),
        (502, "search_unavailable", True), (503, "search_unavailable", True),
        (404, "search_bad_response", False), (400, "search_bad_response", False),
    ],
)  # fmt: skip
def test_http_errors_map_to_stable_codes(status: int, code: str, retryable: bool) -> None:
    error = Server(respond(status, text="nope")).error()
    assert (error.code, error.retryable) == (code, retryable)


def test_format_disabled_error_explains_the_fix() -> None:
    assert "search.formats" in Server(respond(403)).error().detail


def test_rate_limit_reports_retry_after() -> None:
    error = Server(respond(429, headers={"retry-after": "12"})).error()
    assert error.retry_after_s == 12.0


def test_redirects_are_reported_not_followed() -> None:
    server = Server(respond(302, headers={"location": "https://evil.example/search"}))
    error = server.error()
    assert error.code == "search_bad_response" and "redirect" in error.detail
    assert len(server.requests) == 1


def test_an_html_page_instead_of_json_is_a_clear_error() -> None:
    server = Server(
        respond(200, headers={"content-type": "text/html"}, text="<html>captcha</html>")
    )
    error = server.error()
    assert (
        error.code == "search_bad_response"
        and "expected JSON but the server sent text/html" in error.detail
    )
    assert "search.formats" in error.detail


def test_a_response_labelled_html_is_rejected_even_if_the_body_happens_to_be_json() -> None:
    labelled_html = respond(
        200, headers={"content-type": "text/html"}, content=json.dumps(PAYLOAD).encode()
    )
    error = Server(labelled_html).error()
    assert error.code == "search_bad_response" and "expected JSON" in error.detail


@pytest.mark.parametrize(
    ("body", "fragment"),
    [
        ("not json", "not valid JSON"),
        ("[1, 2]", "not an object"),
        ('{"query": "x"}', "no 'results' list"),
        ('{"results": "nope"}', "no 'results' list"),
        ('{"error": "engine failure <b>x</b>", "results": []}', "reported an error"),
    ],
)
def test_malformed_bodies_are_bad_responses(body: str, fragment: str) -> None:
    server = Server(
        respond(200, headers={"content-type": "application/json"}, content=body.encode())
    )
    error = server.error()
    assert error.code == "search_bad_response" and fragment in error.detail


def test_oversized_responses_are_cut_off() -> None:
    big = b'{"results": [], "pad": "' + b"x" * 5000 + b'"}'
    error = Server(
        respond(200, headers={"content-type": "application/json"}, content=big),
        max_response_bytes=1024,
    ).error()
    assert error.code == "search_bad_response" and "larger than 1024" in error.detail


def test_network_failures_are_retryable() -> None:
    def refuse(request: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError("refused")

    def slow(request: httpx.Request) -> httpx.Response:
        raise httpx.ReadTimeout("slow")

    unavailable, timeout = Server(refuse).error(), Server(slow).error()
    assert (unavailable.code, unavailable.retryable) == ("search_unavailable", True)
    assert (timeout.code, timeout.retryable) == ("search_timeout", True)


def test_odd_result_entries_never_crash_the_parser() -> None:
    weird = {"results": [
        {"url": 5, "title": ["a"], "content": {"x": 1}, "engine": 7, "engines": "bing", "score": True, "publishedDate": 12},
        {"url": "https://ok.example/", "title": None, "content": None, "engines": [None, 3, "bing"], "score": "1"},
        None, 3, [],
    ], "number_of_results": "many", "unresponsive_engines": ["x", [], [5], ["e"]]}  # fmt: skip
    response = Server(respond(200, json=weird)).search()
    assert [h.url for h in response.hits] == ["https://ok.example/"]
    assert response.hits[0].engines == ("bing",) and response.hits[0].score is None
    assert response.total_reported is None and any("3 malformed" in w for w in response.warnings)


def test_calls_are_paced_per_provider() -> None:
    server = Server(min_interval_s=2.0)
    server.search()
    server.search()
    assert server.sleeps == [2.0]


def test_the_context_manager_closes_the_client() -> None:
    server = Server()

    async def scenario() -> None:
        async with server.provider as provider:
            await provider.search(SearchQuery(text="x"))
        assert provider._client.is_closed

    asyncio.run(scenario())
