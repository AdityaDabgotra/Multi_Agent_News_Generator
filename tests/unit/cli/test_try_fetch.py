"""The try_fetch command-line tool (offline self-test and a fake-network `get`)."""

from __future__ import annotations

import io
from collections.abc import AsyncIterator
from pathlib import Path

import httpx

from meridian.cli import try_fetch
from meridian.tools.fetch_gateway import StaticResolver


class Chunks(httpx.AsyncByteStream):
    def __init__(self, body: bytes) -> None:
        self.body = body

    async def __aiter__(self) -> AsyncIterator[bytes]:
        yield self.body


def page(request: httpx.Request) -> httpx.Response:
    if request.url.path == "/robots.txt":
        return httpx.Response(404, stream=Chunks(b""))
    if request.url.path == "/moved":
        return httpx.Response(301, headers={"location": "/final"}, stream=Chunks(b""))
    if request.url.path == "/missing":
        return httpx.Response(404, stream=Chunks(b""))
    return httpx.Response(
        200,
        headers={"content-type": "text/html; charset=utf-8"},
        stream=Chunks(b"<p>Hello   world</p>"),
    )


def run(argv: list[str], handler: httpx.MockTransport | None = None) -> tuple[int, str, list[str]]:
    seen: list[str] = []

    def record(request: httpx.Request) -> httpx.Response:
        seen.append(request.url.path)
        return page(request)

    out = io.StringIO()
    code = try_fetch.main(
        argv,
        out=out,
        resolver=StaticResolver({"news.example": ["93.184.216.34"], "evil.example": ["10.0.0.5"]}),
        transport=handler or httpx.MockTransport(record),
    )
    return code, out.getvalue(), seen


def test_selftest_blocks_every_hostile_case_without_any_network_request() -> None:
    out = io.StringIO()
    code = try_fetch.main(["selftest"], out=out)
    text = out.getvalue()
    total = len(try_fetch.SELFTEST_CASES)
    assert code == 0
    assert f"{total} of {total} cases behaved as expected" in text
    assert "Network requests attempted: 0" in text and "FAIL" not in text
    assert "[ambiguous_ip_form] http://2130706433/" in text


def test_get_prints_what_happened(tmp_path: Path) -> None:
    code, text, seen = run(
        ["get", "https://news.example/story", "--config", str(tmp_path / "none.yaml")]
    )
    assert code == 0
    assert "Status:        200" in text and "Content type:  text/html" in text
    assert "Connected to:  93.184.216.34" in text and "SHA-256:" in text
    assert "Start of body: '<p>Hello world</p>'" in text
    assert seen == ["/robots.txt", "/story"] and "robots.txt fetches: 1" in text


def test_get_follows_and_reports_redirects() -> None:
    code, text, _ = run(["get", "https://news.example/moved", "--no-robots"])
    assert (
        code == 0
        and "Redirects:     https://news.example/moved -> https://news.example/final" in text
    )


def test_no_robots_skips_the_robots_request() -> None:
    _, _, seen = run(["get", "https://news.example/story", "--no-robots"])
    assert seen == ["/story"]


def test_blocked_urls_exit_with_a_code_and_explanation() -> None:
    code, text, seen = run(["get", "https://evil.example/"])
    assert code == 1 and "Fetch failed: private_address" in text and "retryable: False" in text
    assert seen == []


def test_http_errors_are_reported_with_status() -> None:
    code, text, _ = run(["get", "https://news.example/missing", "--no-robots"])
    assert code == 1 and "http_error" in text and "HTTP status 404" in text


def test_show_zero_hides_the_body() -> None:
    _, text, _ = run(["get", "https://news.example/story", "--no-robots", "--show", "0"])
    assert "Start of body" not in text


def test_a_broken_config_file_is_a_clear_error(tmp_path: Path) -> None:
    config = tmp_path / "tools.yaml"
    config.write_text("fetch:\n  max_byts: 1\n", encoding="utf-8")
    code, text, seen = run(["get", "https://news.example/story", "--config", str(config)])
    assert code == 2 and "Configuration problem" in text and seen == []


def test_max_bytes_flag_is_applied() -> None:
    code, text, _ = run(["get", "https://news.example/story", "--no-robots", "--max-bytes", "1024"])
    assert code == 0
