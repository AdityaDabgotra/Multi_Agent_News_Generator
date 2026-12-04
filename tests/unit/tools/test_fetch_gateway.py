"""Fetch Gateway: SSRF controls, DNS pinning, redirects, limits, robots, pacing. No network."""

from __future__ import annotations

import asyncio
import gzip
import hashlib
import zlib
from collections.abc import AsyncIterator, Awaitable, Callable
from datetime import UTC, datetime, timedelta
from typing import Any

import httpx
import pytest

from meridian.core.clock import FixedClock
from meridian.tools.fetch_gateway import (
    FetchBlocked,
    FetchConfig,
    FetchGateway,
    FetchHttpError,
    FetchResult,
    FetchTransportError,
    Pacer,
    StaticResolver,
)
from meridian.tools.fetch_gateway.gateway import _bounded_decompress

PUBLIC = "93.184.216.34"
PUBLIC2 = "8.8.8.8"
HOSTS = {
    "news.example": [PUBLIC],
    "other.example": [PUBLIC2],
    "evil.example": ["10.0.0.5"],
    "loop.example": ["127.0.0.1"],
    "meta.example": ["169.254.169.254"],
    "v6loop.example": ["::1"],
    "mapped.example": ["::ffff:7f00:1"],
    "mixed.example": [PUBLIC, "10.0.0.5"],
    "multi.example": ["93.184.216.35", "93.184.216.36", "93.184.216.37", "93.184.216.38"],
    "v6.example": ["2606:4700:4700::1111"],
    "empty.example": [],
}
HTML = {"content-type": "text/html; charset=utf-8"}


class Chunks(httpx.AsyncByteStream):
    """A response body delivered in chunks (like a real network stream); records what was read."""

    def __init__(self, *chunks: bytes, error: Exception | None = None) -> None:
        self.chunks, self.error, self.read = chunks, error, 0

    async def __aiter__(self) -> AsyncIterator[bytes]:
        for chunk in self.chunks:
            self.read += 1
            yield chunk
        if self.error is not None:
            raise self.error


class MustNotBeRead(httpx.AsyncByteStream):
    async def __aiter__(self) -> AsyncIterator[bytes]:
        raise AssertionError("the response body must not be read")
        yield b""  # pragma: no cover


def resp(status: int = 200, body: bytes = b"<html>ok</html>", **headers: str) -> httpx.Response:
    merged = {"content-type": "text/html"} | {k.replace("_", "-"): v for k, v in headers.items()}
    return httpx.Response(status, headers=merged, stream=Chunks(body))


def redirect(location: str, status: int = 302) -> httpx.Response:
    return httpx.Response(status, headers={"location": location}, stream=MustNotBeRead())


Handler = Callable[[httpx.Request], httpx.Response | Awaitable[httpx.Response]]


class World:
    """A gateway wired to a fake network: scripted DNS, scripted server, fake clock and pacer."""

    def __init__(
        self,
        handler: Handler | None = None,
        *,
        hosts: dict[str, list[str]] | Callable[[str, int], list[str]] | None = None,
        **config: Any,
    ) -> None:
        self.requests: list[httpx.Request] = []
        self.handler = handler or (lambda request: resp())
        self.resolver = StaticResolver(HOSTS if hosts is None else hosts)
        self.clock = FixedClock(datetime(2026, 12, 2, 12, 0, tzinfo=UTC))
        self.sleeps: list[float] = []
        self._now = 1000.0

        async def sleep(seconds: float) -> None:
            self.sleeps.append(seconds)
            self._now += seconds

        defaults: dict[str, Any] = {"respect_robots": False, "default_min_interval_s": 0.0}
        self.gateway = FetchGateway(
            FetchConfig(**(defaults | config)),
            resolver=self.resolver,
            transport=httpx.MockTransport(self._serve),
            clock=self.clock,
            pacer=Pacer(monotonic=lambda: self._now, sleep=sleep),
        )

    async def _serve(self, request: httpx.Request) -> httpx.Response:
        self.requests.append(request)
        result = self.handler(request)
        return await result if asyncio.iscoroutine(result) else result  # type: ignore[return-value]

    def fetch(self, url: str, **kwargs: Any) -> FetchResult:
        return asyncio.run(self.gateway.fetch(url, **kwargs))

    def blocked(self, url: str, **kwargs: Any) -> FetchBlocked:
        with pytest.raises(FetchBlocked) as caught:
            self.fetch(url, **kwargs)
        return caught.value

    def paths(self) -> list[str]:
        return [r.url.path for r in self.requests]


# ================================================================== the happy path


def test_fetch_returns_a_complete_result() -> None:
    world = World(lambda r: resp(body=b"<html>hello</html>", etag='"v1"', server="nginx"))
    result = world.fetch("https://news.example/story?id=7#section")
    assert (result.status, result.content_type) == (200, "text/html")
    assert result.body == b"<html>hello</html>" and result.text() == "<html>hello</html>"
    assert result.url == "https://news.example/story?id=7#section"
    assert result.final_url == "https://news.example/story?id=7"
    assert result.redirects == () and result.resolved_ip == PUBLIC and not result.truncated
    assert result.sha256 == hashlib.sha256(b"<html>hello</html>").hexdigest()
    assert result.retrieved_at == datetime(2026, 12, 2, 12, 0, tzinfo=UTC)
    assert result.headers["etag"] == '"v1"' and "server" not in result.headers
    assert world.gateway.stats.requests == 1 and world.gateway.stats.bytes_received == 18


def test_request_is_pinned_to_the_validated_ip_but_keeps_hostname_for_host_and_tls() -> None:
    world = World()
    world.fetch("https://news.example/a")
    request = world.requests[0]
    assert request.url.host == PUBLIC and request.url.port in (None, 443)
    assert request.headers["host"] == "news.example"
    assert request.extensions["sni_hostname"] == "news.example"  # certificate checked by name
    assert world.resolver.calls == ["news.example"]  # resolved exactly once


def test_plain_http_and_non_default_host_header() -> None:
    world = World()
    world.fetch("http://news.example/a")
    assert world.requests[0].headers["host"] == "news.example"
    assert "sni_hostname" not in world.requests[0].extensions
    world2 = World(allowed_ports=(443, 8443))
    world2.fetch("https://news.example:8443/a")
    assert world2.requests[0].headers["host"] == "news.example:8443"
    assert world2.requests[0].url.port == 8443


def test_ipv6_destinations_are_pinned_in_bracket_form() -> None:
    world = World()
    result = world.fetch("https://v6.example/a")
    assert world.requests[0].url.host == "2606:4700:4700::1111"
    assert result.resolved_ip == "2606:4700:4700::1111"


def test_public_ip_literal_urls_skip_dns_and_tls_name_override() -> None:
    world = World()
    world.fetch(f"http://{PUBLIC}/x")
    assert world.resolver.calls == [] and world.requests[0].url.host == PUBLIC
    secure = World()
    secure.fetch(f"https://{PUBLIC}/x")
    assert "sni_hostname" not in secure.requests[0].extensions


def test_outgoing_request_is_minimal_and_identifies_the_bot() -> None:
    world = World(user_agent="MeridianBot/9 (+https://example.org/bot)")
    world.fetch("https://news.example/a")
    headers = world.requests[0].headers
    assert headers["user-agent"] == "MeridianBot/9 (+https://example.org/bot)"
    assert headers["accept-encoding"] == "gzip" and headers["connection"] == "close"
    assert "authorization" not in headers and "cookie" not in headers
    assert world.requests[0].method == "GET"


def test_cookies_from_one_response_are_never_sent_back() -> None:
    world = World(lambda r: resp(**{"set-cookie": "session=abc; Path=/"}))
    world.fetch("https://news.example/a")
    world.fetch("https://news.example/b")
    assert all("cookie" not in r.headers for r in world.requests)


def test_environment_proxies_are_ignored() -> None:
    world = World()
    assert world.gateway._client.trust_env is False


def test_context_manager_closes_the_client() -> None:
    world = World()

    async def scenario() -> None:
        async with world.gateway as gateway:
            await gateway.fetch("https://news.example/a")
        assert gateway._client.is_closed

    asyncio.run(scenario())


# ================================================================== SSRF through the gateway

STATIC_HOSTILE = [
    ("http://127.0.0.1/", "private_address"),
    ("http://169.254.169.254/latest/meta-data/", "private_address"),
    ("http://[::1]/", "private_address"),
    ("http://[::ffff:127.0.0.1]/", "private_address"),
    ("http://2130706433/", "ambiguous_ip_form"),
    ("http://0x7f.1/", "ambiguous_ip_form"),
    ("http://localhost/", "host_denied"),
    ("http://metadata.google.internal/", "host_denied"),
    ("file:///etc/passwd", "scheme_not_allowed"),
    ("gopher://news.example/", "scheme_not_allowed"),
    ("https://good.example@evil.example/", "credentials_in_url"),
    ("https://news.example:6379/", "port_not_allowed"),
    ("http://news.example/\r\nX: y", "bad_url"),
    ("", "bad_url"),
]


@pytest.mark.parametrize(("url", "code"), STATIC_HOSTILE)
def test_statically_hostile_urls_never_cause_dns_or_requests(url: str, code: str) -> None:
    world = World()
    assert world.blocked(url).code == code
    assert world.requests == [] and world.resolver.calls == []
    assert world.gateway.stats.blocked_by_code == {code: 1}


@pytest.mark.parametrize(
    "host", ["evil.example", "loop.example", "meta.example", "v6loop.example", "mapped.example"]
)
def test_names_that_resolve_to_private_addresses_are_blocked_before_any_request(host: str) -> None:
    world = World()
    error = world.blocked(f"https://{host}/")
    assert error.code == "private_address" and not error.retryable
    assert world.requests == []


def test_a_mixed_public_and_private_answer_set_is_blocked() -> None:
    world = World()
    assert world.blocked("https://mixed.example/").code == "private_address"
    assert world.requests == []


def test_an_empty_dns_answer_is_blocked() -> None:
    assert World().blocked("https://empty.example/").code == "no_address"


def test_unresolvable_host_is_a_retryable_transport_error() -> None:
    with pytest.raises(FetchTransportError) as caught:
        World().fetch("https://nowhere.example/")
    assert caught.value.code == "dns_failed" and caught.value.retryable


def test_dns_rebinding_is_defeated_by_pinning_the_validated_address() -> None:
    """DNS answers public on the first lookup and 127.0.0.1 afterwards (classic rebinding)."""
    world = World(hosts=lambda host, n: [PUBLIC] if n == 1 else ["127.0.0.1"])
    world.fetch("https://rebind.example/a")
    assert world.requests[0].url.host == PUBLIC  # connected to the address that was validated
    assert world.resolver.calls == ["rebind.example"]  # and DNS was not consulted again
    assert (
        world.blocked("https://rebind.example/b").code == "private_address"
    )  # a new lookup is checked
    assert len(world.requests) == 1


def test_the_allowed_domain_list_restricts_the_gateway() -> None:
    world = World(allowed_domains=("news.example",))
    world.fetch("https://news.example/a")
    assert world.blocked("https://other.example/a").code == "host_not_allowed"


def test_extra_denied_networks_apply_to_resolved_addresses() -> None:
    world = World(extra_denied_networks=("93.184.216.0/24",))
    assert world.blocked("https://news.example/").code == "private_address"
    assert world.requests == []


# ================================================================== redirects


def test_relative_and_absolute_redirects_are_followed_and_recorded() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        path = request.url.path
        if path == "/a":
            return redirect("/b")
        if path == "/b":
            return redirect("https://other.example/c")
        return resp(body=b"final")

    world = World(handler)
    result = world.fetch("https://news.example/a")
    assert result.body == b"final" and result.final_url == "https://other.example/c"
    assert result.redirects == ("https://news.example/a", "https://news.example/b")
    assert [r.url.host for r in world.requests] == [PUBLIC, PUBLIC, PUBLIC2]
    assert result.resolved_ip == PUBLIC2


@pytest.mark.parametrize(
    ("target", "code"),
    [
        ("http://169.254.169.254/latest/meta-data/", "private_address"),
        ("http://127.0.0.1:80/admin", "private_address"),
        ("http://localhost/", "host_denied"),
        ("http://[::1]/", "private_address"),
        ("http://2130706433/", "ambiguous_ip_form"),
        ("file:///etc/passwd", "scheme_not_allowed"),
        ("gopher://news.example/", "scheme_not_allowed"),
        ("javascript:alert(1)", "bad_redirect"),
        ("https://evil.example/", "private_address"),  # resolves to 10.0.0.5
        ("https://user:pw@other.example/", "credentials_in_url"),
        ("https://other.example:22/", "port_not_allowed"),
        ("//169.254.169.254/x", "private_address"),  # protocol-relative
    ],
)
def test_a_redirect_into_a_forbidden_target_is_blocked_and_never_requested(
    target: str, code: str
) -> None:
    world = World(lambda r: redirect(target))
    assert world.blocked("https://news.example/start").code == code
    assert len(world.requests) == 1  # only the first hop was ever sent


def test_redirect_limit_is_enforced() -> None:
    world = World(lambda r: redirect(f"/{len(r.url.path)}x"), max_redirects=3)
    assert world.blocked("https://news.example/a").code == "too_many_redirects"
    assert len(world.requests) == 4  # the original request plus three redirects


def test_a_redirect_loop_ends_at_the_limit() -> None:
    world = World(lambda r: redirect("/loop"), max_redirects=5)
    assert world.blocked("https://news.example/loop").code == "too_many_redirects"
    assert len(world.requests) == 6


def test_zero_redirects_allowed_blocks_the_first_redirect() -> None:
    world = World(lambda r: redirect("/b"), max_redirects=0)
    assert world.blocked("https://news.example/a").code == "too_many_redirects"


def test_https_to_http_downgrade_is_blocked_by_default_and_can_be_allowed() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        return redirect("http://news.example/b") if request.url.path == "/a" else resp()

    assert World(handler).blocked("https://news.example/a").code == "redirect_downgrade"
    assert World(handler, block_https_downgrade=False).fetch("https://news.example/a").status == 200
    upgrade = World(lambda r: redirect("https://news.example/b") if r.url.path == "/a" else resp())
    assert upgrade.fetch("http://news.example/a").final_url == "https://news.example/b"


def test_redirect_without_location_is_rejected() -> None:
    world = World(lambda r: httpx.Response(302, stream=MustNotBeRead()))
    assert world.blocked("https://news.example/a").code == "bad_redirect"


@pytest.mark.parametrize("status", [301, 302, 303, 307, 308])
def test_all_standard_redirect_statuses_are_followed(status: int) -> None:
    world = World(lambda r: redirect("/b", status) if r.url.path == "/a" else resp(body=b"B"))
    assert world.fetch("https://news.example/a").body == b"B"


def test_redirect_bodies_are_never_read() -> None:
    world = World(lambda r: redirect("/b") if r.url.path == "/a" else resp())
    world.fetch("https://news.example/a")  # MustNotBeRead would raise if the body were read


def test_each_redirect_hop_re_resolves_and_re_pins() -> None:
    world = World(lambda r: redirect("https://other.example/b") if r.url.path == "/a" else resp())
    world.fetch("https://news.example/a")
    assert world.resolver.calls == ["news.example", "other.example"]


# ================================================================== size and encoding


def test_content_length_over_the_cap_is_refused_before_reading_the_body() -> None:
    world = World(
        lambda r: httpx.Response(
            200, headers={"content-type": "text/html", "content-length": "999999999"},
            stream=MustNotBeRead(),
        ),
        max_bytes=2048,
    )  # fmt: skip
    assert world.blocked("https://news.example/big").code == "response_too_large"


def test_a_streamed_body_over_the_cap_is_cut_off_without_trusting_headers() -> None:
    stream = Chunks(*([b"x" * 1000] * 50))
    world = World(
        lambda r: httpx.Response(200, headers={"content-type": "text/html"}, stream=stream),
        max_bytes=2048,
    )
    assert world.blocked("https://news.example/big").code == "response_too_large"
    assert stream.read <= 3  # stopped early instead of downloading everything


def test_a_lying_content_length_cannot_smuggle_a_large_body() -> None:
    stream = Chunks(b"x" * 4000)
    headers = {"content-type": "text/html", "content-length": "10"}
    world = World(lambda r: httpx.Response(200, headers=headers, stream=stream), max_bytes=2048)
    assert world.blocked("https://news.example/lie").code == "response_too_large"


def test_a_body_of_exactly_the_cap_is_accepted() -> None:
    world = World(lambda r: resp(body=b"y" * 2048), max_bytes=2048)
    assert len(world.fetch("https://news.example/exact").body) == 2048
    over = World(lambda r: resp(body=b"y" * 2049), max_bytes=2048)
    assert over.blocked("https://news.example/over").code == "response_too_large"


def test_per_call_max_bytes_override() -> None:
    world = World(lambda r: resp(body=b"z" * 5000))
    assert world.blocked("https://news.example/a", max_bytes=2048).code == "response_too_large"
    assert len(world.fetch("https://news.example/a").body) == 5000


def test_gzip_bodies_are_decoded_and_counted_after_decoding() -> None:
    payload = b"<html>" + b"hello " * 500 + b"</html>"
    world = World(lambda r: resp(body=gzip.compress(payload), content_encoding="gzip"))
    assert world.fetch("https://news.example/gz").body == payload


def test_gzip_split_across_many_tiny_chunks_decodes() -> None:
    payload = b"<p>" + b"chunked " * 300 + b"</p>"
    packed = gzip.compress(payload)
    chunks = [packed[i : i + 7] for i in range(0, len(packed), 7)]
    stream = Chunks(*chunks)
    headers = {"content-type": "text/html", "content-encoding": "gzip"}
    world = World(lambda r: httpx.Response(200, headers=headers, stream=stream))
    assert world.fetch("https://news.example/gz").body == payload


def test_a_gzip_bomb_is_stopped_at_the_decoded_size_cap() -> None:
    bomb = gzip.compress(b"\0" * 200_000_000)  # ~200 KB of zeros inflates to 200 MB
    assert len(bomb) < 300_000
    world = World(lambda r: resp(body=bomb, content_encoding="gzip"), max_bytes=4096)
    assert world.blocked("https://news.example/bomb").code == "response_too_large"


def test_deflate_is_decoded_too() -> None:
    world = World(lambda r: resp(body=zlib.compress(b"deflated"), content_encoding="deflate"))
    assert world.fetch("https://news.example/d").body == b"deflated"


def test_corrupt_compressed_body_is_blocked_not_crashed() -> None:
    world = World(lambda r: resp(body=b"this is not gzip", content_encoding="gzip"))
    assert world.blocked("https://news.example/bad").code == "bad_content_encoding"


@pytest.mark.parametrize("encoding", ["br", "zstd", "gzip, br", "compress", "gzip, gzip"])
def test_unsupported_content_encodings_are_refused(encoding: str) -> None:
    world = World(lambda r: resp(content_encoding=encoding))
    assert world.blocked("https://news.example/enc").code == "unsupported_content_encoding"


# ================================================================== content types


@pytest.mark.parametrize(
    "content_type",
    ["text/html", "TEXT/HTML; charset=UTF-8", "application/xhtml+xml", "text/plain",
     "application/json", "application/rss+xml; charset=utf-8", "application/pdf"],
)  # fmt: skip
def test_allowed_content_types_pass(content_type: str) -> None:
    world = World(lambda r: resp(content_type=content_type))
    assert world.fetch("https://news.example/a").content_type == content_type.split(";")[0].lower()


@pytest.mark.parametrize(
    "content_type",
    ["application/octet-stream", "image/png", "video/mp4", "application/x-msdownload", "text/htmlx",
     "application/javascript", ""],
)  # fmt: skip
def test_other_content_types_are_blocked_before_the_body_is_read(content_type: str) -> None:
    headers = {"content-type": content_type} if content_type else {}
    world = World(lambda r: httpx.Response(200, headers=headers, stream=MustNotBeRead()))
    assert world.blocked("https://news.example/a").code == "content_type_not_allowed"


def test_per_call_content_type_override_supports_wildcards() -> None:
    world = World(lambda r: resp(content_type="image/png", body=b"\x89PNG"))
    assert world.blocked("https://news.example/a").code == "content_type_not_allowed"
    assert (
        world.fetch("https://news.example/a", allowed_content_types=("image/*",)).body == b"\x89PNG"
    )


@pytest.mark.parametrize(
    ("raw", "charset_header", "expected"),
    [
        ("café".encode(), "text/html; charset=utf-8", "café"),
        ("café".encode("latin-1"), "text/html; charset=ISO-8859-1", "café"),
        ("café".encode("latin-1"), "text/html", "caf\ufffd"),
        (b"abc", "text/html; charset=not-a-real-charset", "abc"),
        ("é".encode(), 'text/html; charset="utf-8"', "é"),
    ],
)
def test_text_decoding_uses_the_declared_charset_and_never_raises(
    raw: bytes, charset_header: str, expected: str
) -> None:
    world = World(lambda r: resp(body=raw, content_type=charset_header))
    assert world.fetch("https://news.example/a").text() == expected


# =========================================================== HTTP status and transport errors


@pytest.mark.parametrize(
    ("status", "retryable"),
    [(400, False), (401, False), (403, False), (404, False), (410, False), (429, True),
     (500, True), (502, True), (503, True), (504, True), (408, True)],
)  # fmt: skip
def test_error_statuses_raise_http_errors_with_retryability(status: int, retryable: bool) -> None:
    world = World(lambda r: httpx.Response(status, stream=MustNotBeRead()))
    with pytest.raises(FetchHttpError) as caught:
        world.fetch("https://news.example/a")
    assert caught.value.status == status and caught.value.retryable is retryable


def test_retry_after_is_reported() -> None:
    world = World(
        lambda r: httpx.Response(503, headers={"retry-after": "42"}, stream=MustNotBeRead())
    )
    with pytest.raises(FetchHttpError) as caught:
        world.fetch("https://news.example/a")
    assert caught.value.retry_after_s == 42.0


def test_connection_failure_falls_back_to_the_next_address() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.host == "93.184.216.35":
            raise httpx.ConnectError("refused")
        return resp()

    world = World(handler)
    result = world.fetch("https://multi.example/a")
    assert result.resolved_ip == "93.184.216.36"
    assert [r.url.host for r in world.requests] == ["93.184.216.35", "93.184.216.36"]


def test_all_addresses_failing_is_a_retryable_error_and_attempts_are_capped() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        raise httpx.ConnectTimeout("slow")

    world = World(handler, max_connect_attempts=2)
    with pytest.raises(FetchTransportError) as caught:
        world.fetch("https://multi.example/a")
    assert caught.value.code == "connect_failed" and caught.value.retryable
    assert len(world.requests) == 2


def test_read_timeouts_and_broken_connections_are_transport_errors() -> None:
    def timeout(request: httpx.Request) -> httpx.Response:
        raise httpx.ReadTimeout("slow")

    with pytest.raises(FetchTransportError) as caught:
        World(timeout).fetch("https://news.example/a")
    assert caught.value.code == "timeout"

    def broken(request: httpx.Request) -> httpx.Response:
        raise httpx.ReadError("reset")

    with pytest.raises(FetchTransportError) as caught2:
        World(broken).fetch("https://news.example/a")
    assert caught2.value.code == "connect_failed"


def test_failures_while_streaming_the_body_are_transport_errors() -> None:
    def stalls(request: httpx.Request) -> httpx.Response:
        stream = Chunks(b"part", error=httpx.ReadTimeout("stalled"))
        return httpx.Response(200, headers={"content-type": "text/html"}, stream=stream)

    with pytest.raises(FetchTransportError) as caught:
        World(stalls).fetch("https://news.example/a")
    assert caught.value.code == "timeout"


def test_the_total_deadline_covers_slow_servers() -> None:
    async def slow(request: httpx.Request) -> httpx.Response:
        await asyncio.sleep(5)
        return resp()

    world = World(slow, total_timeout_s=0.05)
    with pytest.raises(FetchTransportError) as caught:
        world.fetch("https://news.example/a")
    assert caught.value.code == "timeout" and caught.value.retryable


# ================================================================== robots.txt


def robots_site(robots: str, *, status: int = 200, page: bytes = b"page") -> Handler:
    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path == "/robots.txt":
            if status != 200:
                return httpx.Response(status, stream=MustNotBeRead())
            return resp(body=robots.encode(), content_type="text/plain")
        return resp(body=page)

    return handler


def test_robots_disallow_blocks_the_fetch_but_other_paths_pass() -> None:
    world = World(robots_site("User-agent: *\nDisallow: /private/\n"), respect_robots=True)
    assert world.fetch("https://news.example/public").body == b"page"
    error = world.blocked("https://news.example/private/doc")
    assert error.code == "robots_disallowed" and not error.retryable
    assert "/private/doc" not in [p for p in world.paths() if p != "/robots.txt"][1:]


def test_robots_wildcards_are_honoured() -> None:
    world = World(
        robots_site("User-agent: *\nDisallow: /*.pdf$\nDisallow: /a/*/draft\n"), respect_robots=True
    )
    assert world.blocked("https://news.example/files/x.pdf").code == "robots_disallowed"
    assert world.blocked("https://news.example/a/1/draft").code == "robots_disallowed"
    assert world.fetch("https://news.example/files/x.pdf?download=1").status == 200


def test_robots_group_for_our_own_token_takes_precedence() -> None:
    robots = "User-agent: *\nDisallow: /\n\nUser-agent: MeridianBot\nDisallow: /nope\n"
    world = World(robots_site(robots), respect_robots=True)
    assert world.fetch("https://news.example/yes").status == 200
    assert world.blocked("https://news.example/nope").code == "robots_disallowed"


def test_robots_is_fetched_once_per_origin_and_cached() -> None:
    world = World(robots_site("User-agent: *\nDisallow:\n"), respect_robots=True)
    for page in ("/a", "/b", "/c"):
        world.fetch(f"https://news.example{page}")
    assert world.paths().count("/robots.txt") == 1
    assert world.gateway.stats.robots_fetches == 1


def test_robots_cache_expires() -> None:
    world = World(robots_site("User-agent: *\nDisallow:\n"), respect_robots=True, robots_ttl_s=100)
    world.fetch("https://news.example/a")
    world.clock.advance(timedelta(seconds=99))
    world.fetch("https://news.example/b")
    assert world.paths().count("/robots.txt") == 1
    world.clock.advance(timedelta(seconds=2))
    world.fetch("https://news.example/c")
    assert world.paths().count("/robots.txt") == 2


def test_each_origin_has_its_own_robots_rules() -> None:
    world = World(robots_site("User-agent: *\nDisallow:\n"), respect_robots=True)
    world.fetch("https://news.example/a")
    world.fetch("http://news.example/a")  # different scheme = different origin
    world.fetch("https://other.example/a")
    assert world.paths().count("/robots.txt") == 3


@pytest.mark.parametrize("status", [404, 410, 401, 403])
def test_a_missing_or_forbidden_robots_file_means_no_restrictions(status: int) -> None:
    world = World(robots_site("", status=status), respect_robots=True)
    assert world.fetch("https://news.example/anything").status == 200


@pytest.mark.parametrize("status", [500, 502, 503])
def test_an_erroring_robots_file_blocks_everything_until_the_short_ttl_passes(status: int) -> None:
    broken = {"on": True}

    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path == "/robots.txt" and broken["on"]:
            return httpx.Response(status, stream=MustNotBeRead())
        return resp()

    world = World(handler, respect_robots=True, robots_error_ttl_s=60)
    assert world.blocked("https://news.example/a").code == "robots_disallowed"
    assert world.blocked("https://news.example/b").code == "robots_disallowed"
    assert world.paths().count("/robots.txt") == 1  # not hammered
    broken["on"] = False
    world.clock.advance(timedelta(seconds=61))
    assert world.fetch("https://news.example/a").status == 200


def test_an_unreachable_robots_file_blocks_the_fetch() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path == "/robots.txt":
            raise httpx.ConnectError("down")
        return resp()

    assert (
        World(handler, respect_robots=True).blocked("https://news.example/a").code
        == "robots_disallowed"
    )


def test_a_robots_redirect_to_a_private_address_is_not_followed() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path == "/robots.txt":
            return redirect("http://169.254.169.254/robots.txt")
        return resp()

    world = World(handler, respect_robots=True)
    assert world.blocked("https://news.example/a").code == "robots_disallowed"
    assert all(r.url.host != "169.254.169.254" for r in world.requests)


def test_a_robots_redirect_within_the_site_is_followed() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path == "/robots.txt":
            return redirect("/files/robots.txt")
        if request.url.path == "/files/robots.txt":
            return resp(body=b"User-agent: *\nDisallow: /x\n", content_type="text/plain")
        return resp()

    world = World(handler, respect_robots=True)
    assert world.blocked("https://news.example/x").code == "robots_disallowed"


def test_robots_larger_than_the_cap_is_truncated_not_rejected() -> None:
    body = b"User-agent: *\nDisallow: /x\n#" + b"a" * (600 * 1024) + b"\nDisallow: /\n"
    world = World(robots_site(body.decode()), respect_robots=True)
    assert world.blocked("https://news.example/x").code == "robots_disallowed"  # early rules apply
    assert world.fetch("https://news.example/other").status == 200  # rules after the cap do not


def test_a_robots_file_served_as_a_non_text_type_is_ignored() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path == "/robots.txt":
            return resp(body=b"\x00\x01", content_type="application/octet-stream")
        return resp()

    assert World(handler, respect_robots=True).fetch("https://news.example/a").status == 200


def test_robots_checks_can_be_disabled_globally_or_per_call() -> None:
    robots = robots_site("User-agent: *\nDisallow: /\n")
    off = World(robots, respect_robots=False)
    assert off.fetch("https://news.example/a").status == 200 and "/robots.txt" not in off.paths()
    on = World(robots, respect_robots=True)
    assert on.fetch("https://news.example/a", respect_robots=False).status == 200


def test_redirect_hops_are_checked_against_their_own_robots_rules() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path == "/robots.txt":
            if request.url.host == PUBLIC2:
                return resp(body=b"User-agent: *\nDisallow: /secret\n", content_type="text/plain")
            return resp(body=b"User-agent: *\nDisallow:\n", content_type="text/plain")
        return redirect("https://other.example/secret") if request.url.path == "/go" else resp()

    world = World(handler, respect_robots=True)
    assert world.blocked("https://news.example/go").code == "robots_disallowed"


def test_the_robots_request_is_itself_ssrf_checked_and_uses_the_bot_user_agent() -> None:
    world = World(robots_site("User-agent: *\nDisallow:\n"), respect_robots=True)
    world.fetch("https://news.example/a")
    robots_request = next(r for r in world.requests if r.url.path == "/robots.txt")
    assert robots_request.url.host == PUBLIC and robots_request.headers["user-agent"].startswith(
        "MeridianBot"
    )
    blocked = World(robots_site(""), respect_robots=True)
    blocked.blocked("https://evil.example/a")
    assert blocked.requests == []


# ================================================================== pacing and crawl-delay


def test_requests_to_one_host_are_spaced_by_the_minimum_interval() -> None:
    world = World(default_min_interval_s=2.0)
    for _ in range(3):
        world.fetch("https://news.example/a")
    assert world.sleeps == [2.0, 2.0]


def test_different_hosts_do_not_slow_each_other() -> None:
    world = World(default_min_interval_s=2.0)
    world.fetch("https://news.example/a")
    world.fetch("https://other.example/a")
    assert world.sleeps == []


def test_the_interval_can_be_overridden_per_call() -> None:
    world = World(default_min_interval_s=2.0)
    world.fetch("https://news.example/a", min_interval_s=0)
    world.fetch("https://news.example/a", min_interval_s=0)
    assert world.sleeps == []


def test_robots_crawl_delay_raises_the_interval() -> None:
    world = World(robots_site("User-agent: *\nCrawl-delay: 5\n"), respect_robots=True)
    world.fetch("https://news.example/a")
    world.fetch("https://news.example/b")
    assert world.sleeps == [5.0]


def test_a_crawl_delay_above_the_cap_blocks_instead_of_hammering_or_stalling() -> None:
    world = World(
        robots_site("User-agent: *\nCrawl-delay: 3600\n"), respect_robots=True, max_crawl_delay_s=30
    )
    assert world.blocked("https://news.example/a").code == "crawl_delay_too_long"
    assert world.paths() == ["/robots.txt"]


# ================================================================== statistics


def test_statistics_count_requests_blocks_and_bytes() -> None:
    world = World(lambda r: resp(body=b"12345"))
    world.fetch("https://news.example/a")
    world.blocked("http://127.0.0.1/")
    world.blocked("https://evil.example/")
    stats = world.gateway.stats
    assert (stats.requests, stats.blocked, stats.bytes_received) == (1, 2, 5)
    assert stats.blocked_by_code == {"private_address": 2}


@pytest.mark.parametrize(
    "location",
    [
        "http://[::1",
        "http://exa mple.com/",
        "https://",
        "http://[zzz]/",
        "https://x.example:99999/",
    ],
)
def test_malformed_location_headers_are_blocked_cleanly_and_never_crash_the_gateway(
    location: str,
) -> None:
    """httpx raises InvalidURL for these inside send(); only FetchError types may escape."""
    world = World(lambda r: redirect(location))
    error = world.blocked("https://news.example/a")
    assert error.code in ("bad_redirect", "bad_url", "bad_host", "too_many_redirects")
    assert not error.retryable
    assert len(world.requests) <= 6  # bounded by the redirect cap


def test_bounded_decompression_never_produces_more_than_the_room_plus_one_byte() -> None:
    """Directly proves memory stays bounded: a 200 MB bomb yields at most room + 1 bytes."""
    bomb = gzip.compress(b"\0" * 200_000_000)
    decoder = zlib.decompressobj(wbits=31)
    produced = _bounded_decompress(decoder, bomb, room=4096)
    assert len(produced) == 4097


def test_bounded_decompression_handles_normal_data_and_chunk_boundaries() -> None:
    payload = bytes(range(256)) * 40
    packed = gzip.compress(payload)
    decoder = zlib.decompressobj(wbits=31)
    out = b"".join(
        _bounded_decompress(decoder, packed[i : i + 5], room=len(payload))
        for i in range(0, len(packed), 5)
    )
    assert out == payload
