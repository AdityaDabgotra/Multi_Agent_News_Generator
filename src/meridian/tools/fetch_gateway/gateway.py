"""The Fetch Gateway (S02): the ONLY code in Meridian that sends HTTP requests to the open web.

Per hop (the first request and every redirect), in this order:

1. static URL policy (``security.validate_url``: scheme, credentials, port, host form, local names);
2. DNS resolution, ONCE, and validation of the whole answer set (``security.validate_resolved``);
3. robots.txt (RFC 9309) unless disabled; its own fetch goes through steps 1, 2 and 4 to 6;
4. per-host pacing (minimum interval, robots ``Crawl-delay``);
5. connection to the PINNED IP address: the request URL contains the validated IP, the ``Host``
   header and TLS SNI/certificate name keep the hostname. DNS is never consulted again for that
   hop, so DNS rebinding between check and use is impossible;
6. a bounded read: content type allow-list before reading, decoded-size cap while reading
   (gzip/deflate are decoded here with an output limit, so a decompression bomb cannot expand
   past the cap), and an overall deadline.

Redirects are followed manually (never by the HTTP client) up to ``max_redirects`` and each target
repeats steps 1 to 6; an https to http downgrade is refused by default. No cookies, no
credentials, no proxy settings from the environment are ever sent or used.

Everything with side effects is injectable (resolver, transport, clock, pacer) so tests run
offline. Blueprint references: sections 9.3 and 12.1, NFR-SEC-01.
"""

from __future__ import annotations

import asyncio
import fnmatch
import hashlib
import ipaddress
import zlib
from collections.abc import Mapping
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from types import TracebackType
from urllib.parse import urljoin

import httpx

from meridian.core.clock import Clock, SystemClock
from meridian.security import (
    CheckedUrl,
    UrlBlocked,
    UrlPolicy,
    validate_resolved,
    validate_url,
)
from meridian.tools.fetch_gateway.config import FetchConfig
from meridian.tools.fetch_gateway.errors import (
    BAD_ENCODING,
    BAD_REDIRECT,
    CONNECT_FAILED,
    CONTENT_TYPE_NOT_ALLOWED,
    CRAWL_DELAY_TOO_LONG,
    HTTP_ERROR,
    REDIRECT_DOWNGRADE,
    RESPONSE_TOO_LARGE,
    ROBOTS_DISALLOWED,
    TIMEOUT,
    TOO_MANY_REDIRECTS,
    UNSUPPORTED_ENCODING,
    FetchBlocked,
    FetchError,
    FetchHttpError,
    FetchTransportError,
)
from meridian.tools.fetch_gateway.pacer import Pacer
from meridian.tools.fetch_gateway.resolver import Resolver, SystemResolver
from meridian.tools.fetch_gateway.robots import (
    ALLOW_ALL,
    DISALLOW_ALL,
    RobotsRules,
    parse_robots,
)

_REDIRECT_STATUSES = frozenset({301, 302, 303, 307, 308})
_KEPT_HEADERS = (
    "content-type",
    "content-language",
    "last-modified",
    "etag",
    "date",
    "cache-control",
)
_RETRYABLE_STATUSES = frozenset({408, 425, 429, 500, 502, 503, 504})


@dataclass(frozen=True)
class FetchResult:
    """A successfully fetched document. ``body`` holds the DECODED bytes."""

    url: str  # as requested
    final_url: str  # after redirects
    status: int
    content_type: str  # media type only, lowercase (e.g. "text/html")
    body: bytes
    headers: Mapping[str, str]
    redirects: tuple[str, ...]  # every intermediate URL, in order
    resolved_ip: str  # the address actually connected to
    retrieved_at: datetime
    sha256: str
    truncated: bool = False  # only ever True for robots.txt (parsed up to the cap)

    def text(self) -> str:
        """Decode with the declared charset (default UTF-8); undecodable bytes become U+FFFD."""
        declared = self.headers.get("content-type", "")
        charset = "utf-8"
        for part in declared.split(";")[1:]:
            key, _, value = part.partition("=")
            if key.strip().lower() == "charset" and value.strip():
                charset = value.strip().strip("\"'").lower()
        try:
            return self.body.decode(charset, errors="replace")
        except LookupError:
            return self.body.decode("utf-8", errors="replace")


@dataclass
class _Hop:
    status: int
    headers: httpx.Headers
    body: bytes
    truncated: bool
    ip: str


@dataclass
class _RobotsEntry:
    rules: RobotsRules
    expires_at: datetime


@dataclass
class GatewayStats:
    requests: int = 0
    blocked: int = 0
    bytes_received: int = 0
    robots_fetches: int = 0
    blocked_by_code: dict[str, int] = field(default_factory=dict)


def _parse_retry_after(value: str | None) -> float | None:
    try:
        seconds = float(value.strip()) if value else None
    except ValueError:
        return None
    return seconds if seconds is not None and seconds >= 0 else None


def _media_type(headers: httpx.Headers) -> str:
    return str(headers.get("content-type", "")).split(";", 1)[0].strip().lower()


def _type_allowed(media_type: str, allowed: tuple[str, ...]) -> bool:
    return bool(media_type) and any(fnmatch.fnmatchcase(media_type, pattern) for pattern in allowed)


class FetchGateway:
    def __init__(
        self,
        config: FetchConfig | None = None,
        *,
        resolver: Resolver | None = None,
        transport: httpx.AsyncBaseTransport | None = None,
        clock: Clock | None = None,
        pacer: Pacer | None = None,
    ) -> None:
        self.config = config or FetchConfig()
        self._resolver: Resolver = resolver or SystemResolver()
        self._clock: Clock = clock or SystemClock()
        self._pacer = pacer or Pacer()
        self._policy = UrlPolicy(
            allowed_schemes=self.config.allowed_schemes,
            allowed_ports=self.config.allowed_ports,
            allowed_domains=self.config.allowed_domains,
            extra_denied_networks=self.config.extra_denied_networks,
        )
        self._robots: dict[str, _RobotsEntry] = {}
        self.stats = GatewayStats()
        self._client = httpx.AsyncClient(
            transport=transport,
            follow_redirects=False,
            trust_env=False,  # never pick up proxy or CA settings from the environment
            timeout=httpx.Timeout(
                connect=self.config.connect_timeout_s,
                read=self.config.read_timeout_s,
                write=self.config.read_timeout_s,
                pool=self.config.connect_timeout_s,
            ),
        )

    async def __aenter__(self) -> FetchGateway:
        return self

    async def __aexit__(
        self,
        exc_type: type[BaseException] | None,
        exc: BaseException | None,
        tb: TracebackType | None,
    ) -> None:
        await self.aclose()

    async def aclose(self) -> None:
        await self._client.aclose()

    # ------------------------------------------------------------------ public API

    async def fetch(
        self,
        url: str,
        *,
        respect_robots: bool | None = None,
        min_interval_s: float | None = None,
        max_bytes: int | None = None,
        allowed_content_types: tuple[str, ...] | None = None,
    ) -> FetchResult:
        """Fetch ``url`` safely.

        Raises ``FetchBlocked``, ``FetchTransportError`` or ``FetchHttpError``.
        """
        result = await self._guarded(
            url,
            check_robots=self.config.respect_robots if respect_robots is None else respect_robots,
            min_interval_s=self.config.default_min_interval_s
            if min_interval_s is None
            else min_interval_s,
            max_bytes=max_bytes or self.config.max_bytes,
            allowed_types=allowed_content_types or self.config.allowed_content_types,
            truncate_ok=False,
        )
        if not 200 <= result.status < 300:
            raise FetchHttpError(
                HTTP_ERROR,
                f"{result.final_url} answered HTTP {result.status}",
                retryable=result.status in _RETRYABLE_STATUSES,
                status=result.status,
                retry_after_s=_parse_retry_after(result.headers.get("retry-after")),
            )
        return result

    # ------------------------------------------------------------------ pipeline

    async def _guarded(self, url: str, **options: object) -> FetchResult:
        """Run the chain under the overall deadline and keep the statistics."""
        try:
            async with asyncio.timeout(self.config.total_timeout_s):
                return await self._chain(url, **options)  # type: ignore[arg-type]
        except TimeoutError as exc:
            raise FetchTransportError(
                TIMEOUT, f"exceeded {self.config.total_timeout_s}s for {url}"
            ) from exc
        except FetchBlocked as exc:
            self.stats.blocked += 1
            self.stats.blocked_by_code[exc.code] = self.stats.blocked_by_code.get(exc.code, 0) + 1
            raise

    def _check(self, url: str) -> CheckedUrl:
        try:
            return validate_url(url, self._policy)
        except UrlBlocked as exc:
            raise FetchBlocked(exc.reason.value, exc.detail) from exc

    async def _addresses(self, checked: CheckedUrl) -> list[str]:
        """Resolve once and validate the whole set; returns the addresses we may connect to."""
        if checked.ip_literal is not None:
            return [str(checked.ip_literal)]  # already validated by validate_url
        answers = await self._resolver.resolve(checked.host, checked.port)
        try:
            validated = validate_resolved(checked.host, answers, self._policy)
        except UrlBlocked as exc:
            raise FetchBlocked(exc.reason.value, exc.detail) from exc
        return [str(ip) for ip in validated]

    async def _chain(
        self,
        url: str,
        *,
        check_robots: bool,
        min_interval_s: float,
        max_bytes: int,
        allowed_types: tuple[str, ...],
        truncate_ok: bool,
    ) -> FetchResult:
        redirects: list[str] = []
        current = url
        previous_scheme: str | None = None
        for hop_number in range(self.config.max_redirects + 1):
            checked = self._check(current)
            if (
                previous_scheme == "https"
                and checked.scheme == "http"
                and self.config.block_https_downgrade
            ):
                raise FetchBlocked(REDIRECT_DOWNGRADE, f"redirect from https to {checked.url}")
            addresses = await self._addresses(checked)
            interval = min_interval_s
            if check_robots:
                rules = await self._robots_rules(checked)
                if not rules.allowed(checked.path_and_query):
                    raise FetchBlocked(ROBOTS_DISALLOWED, f"robots.txt disallows {checked.url}")
                if rules.crawl_delay is not None:
                    if rules.crawl_delay > self.config.max_crawl_delay_s:
                        raise FetchBlocked(
                            CRAWL_DELAY_TOO_LONG,
                            f"{checked.host} asks for Crawl-delay {rules.crawl_delay}s "
                            f"(cap {self.config.max_crawl_delay_s}s)",
                        )
                    interval = max(interval, rules.crawl_delay)
            await self._pacer.wait(checked.host, interval)
            hop = await self._send(checked, addresses, max_bytes, allowed_types, truncate_ok)
            if hop.status in _REDIRECT_STATUSES:
                location = hop.headers.get("location", "").strip()
                if not location:
                    raise FetchBlocked(BAD_REDIRECT, f"HTTP {hop.status} without a Location header")
                if hop_number >= self.config.max_redirects:
                    raise FetchBlocked(
                        TOO_MANY_REDIRECTS, f"more than {self.config.max_redirects} redirects"
                    )
                redirects.append(checked.url)
                previous_scheme = checked.scheme
                current = urljoin(checked.url, location)
                continue
            media = _media_type(hop.headers)
            return FetchResult(
                url=url,
                final_url=checked.url,
                status=hop.status,
                content_type=media,
                body=hop.body,
                headers={k: hop.headers[k] for k in _KEPT_HEADERS if k in hop.headers}
                | (
                    {"retry-after": hop.headers["retry-after"]}
                    if "retry-after" in hop.headers
                    else {}
                ),
                redirects=tuple(redirects),
                resolved_ip=hop.ip,
                retrieved_at=self._clock.now(),
                sha256=hashlib.sha256(hop.body).hexdigest(),
                truncated=hop.truncated,
            )
        raise FetchBlocked(TOO_MANY_REDIRECTS, f"more than {self.config.max_redirects} redirects")

    # ------------------------------------------------------------------ one request

    async def _send(
        self,
        checked: CheckedUrl,
        addresses: list[str],
        max_bytes: int,
        allowed_types: tuple[str, ...],
        truncate_ok: bool,
    ) -> _Hop:
        host_header = (
            checked.host if checked.port in (80, 443) else f"{checked.host}:{checked.port}"
        )
        if checked.ip_literal is not None and checked.ip_literal.version == 6:
            host_header = f"[{checked.host}]" + (
                "" if checked.port in (80, 443) else f":{checked.port}"
            )
        headers = {
            "Host": host_header,
            "User-Agent": self.config.user_agent,
            "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.1",
            "Accept-Encoding": "gzip",
            "Connection": "close",
        }
        extensions: dict[str, object] = {}
        if checked.scheme == "https" and checked.ip_literal is None:
            extensions["sni_hostname"] = checked.host  # certificate is checked against the hostname
        last_error: Exception | None = None
        for address in addresses[: self.config.max_connect_attempts]:
            shown = f"[{address}]" if ipaddress.ip_address(address).version == 6 else address
            request = self._client.build_request(
                "GET",
                f"{checked.scheme}://{shown}:{checked.port}{checked.path_and_query}",
                headers=headers,
                extensions=extensions,
            )
            self.stats.requests += 1
            try:
                response = await self._client.send(request, stream=True)
            except (httpx.ConnectError, httpx.ConnectTimeout) as exc:
                last_error = exc
                continue
            except httpx.TimeoutException as exc:
                raise FetchTransportError(
                    TIMEOUT, f"{checked.host} timed out ({type(exc).__name__})"
                ) from exc
            except httpx.InvalidURL as exc:
                # httpx pre-computes the redirect target even when told not to follow it
                raise FetchBlocked(BAD_REDIRECT, f"unusable Location header ({exc})") from exc
            except httpx.RemoteProtocolError as exc:
                if "location header" in str(exc).lower():
                    raise FetchBlocked(BAD_REDIRECT, f"unusable Location header ({exc})") from exc
                raise FetchTransportError(
                    CONNECT_FAILED, f"protocol error from {checked.host} ({exc})"
                ) from exc
            except httpx.HTTPError as exc:
                raise FetchTransportError(
                    CONNECT_FAILED, f"request to {checked.host} failed ({type(exc).__name__})"
                ) from exc
            try:
                self._client.cookies.clear()  # nothing is remembered between requests
                return await self._read(response, address, max_bytes, allowed_types, truncate_ok)
            except httpx.TimeoutException as exc:
                raise FetchTransportError(
                    TIMEOUT, f"{checked.host} timed out while sending the body"
                ) from exc
            except httpx.TransportError as exc:
                raise FetchTransportError(
                    CONNECT_FAILED, f"connection to {checked.host} broke ({type(exc).__name__})"
                ) from exc
            finally:
                await response.aclose()
        raise FetchTransportError(
            CONNECT_FAILED,
            f"could not connect to {checked.host} "
            f"({type(last_error).__name__ if last_error else 'no address'})",
        )

    async def _read(
        self,
        response: httpx.Response,
        address: str,
        max_bytes: int,
        allowed_types: tuple[str, ...],
        truncate_ok: bool,
    ) -> _Hop:
        status = response.status_code
        if status in _REDIRECT_STATUSES or not 200 <= status < 300:
            return _Hop(status, response.headers, b"", False, address)  # body is never read
        media = _media_type(response.headers)
        if not _type_allowed(media, allowed_types):
            raise FetchBlocked(
                CONTENT_TYPE_NOT_ALLOWED, f"content type {media or '(missing)'!r} is not allowed"
            )
        encoding = response.headers.get("content-encoding", "identity").strip().lower()
        decoder: zlib._Decompress | None
        if encoding in ("", "identity"):
            decoder = None
            declared = response.headers.get("content-length", "")
            if declared.isdigit() and int(declared) > max_bytes and not truncate_ok:
                raise FetchBlocked(
                    RESPONSE_TOO_LARGE, f"Content-Length {declared} exceeds {max_bytes} bytes"
                )
        elif encoding in ("gzip", "x-gzip"):
            decoder = zlib.decompressobj(wbits=31)
        elif encoding == "deflate":
            decoder = zlib.decompressobj(wbits=15)
        else:
            raise FetchBlocked(
                UNSUPPORTED_ENCODING, f"content encoding {encoding!r} is not supported"
            )
        chunks: list[bytes] = []
        total = 0
        truncated = False
        async for raw in response.aiter_raw():
            room = max_bytes - total
            try:
                data = raw if decoder is None else _bounded_decompress(decoder, raw, room)
            except zlib.error as exc:
                raise FetchBlocked(BAD_ENCODING, f"corrupt {encoding} body ({exc})") from exc
            if len(data) > room:
                if not truncate_ok:
                    raise FetchBlocked(RESPONSE_TOO_LARGE, f"response exceeds {max_bytes} bytes")
                data, truncated = data[:room], True
            chunks.append(data)
            total += len(data)
            if truncated:
                break
        self.stats.bytes_received += total
        return _Hop(status, response.headers, b"".join(chunks), truncated, address)

    # ------------------------------------------------------------------ robots.txt

    async def _robots_rules(self, checked: CheckedUrl) -> RobotsRules:
        cached = self._robots.get(checked.origin)
        now = self._clock.now()
        if cached is not None and cached.expires_at > now:
            return cached.rules
        rules, ttl = await self._load_robots(checked)
        self._robots[checked.origin] = _RobotsEntry(rules, now + timedelta(seconds=ttl))
        return rules

    async def _load_robots(self, checked: CheckedUrl) -> tuple[RobotsRules, float]:
        """RFC 9309: 2xx parse; 4xx = no robots (allow); 5xx or unreachable = disallow for now."""
        self.stats.robots_fetches += 1
        try:
            result = await self._guarded(
                f"{checked.origin}/robots.txt",
                check_robots=False,
                min_interval_s=self.config.default_min_interval_s,
                max_bytes=self.config.robots_max_bytes,
                allowed_types=("text/*",),
                truncate_ok=True,
            )
        except FetchBlocked as exc:
            if exc.code == CONTENT_TYPE_NOT_ALLOWED:
                return ALLOW_ALL, self.config.robots_ttl_s  # robots.txt served as a non-text file
            return DISALLOW_ALL, self.config.robots_error_ttl_s
        except FetchError:
            return DISALLOW_ALL, self.config.robots_error_ttl_s
        if 200 <= result.status < 300:
            rules = parse_robots(result.text(), self.config.robots_token)
            return rules, self.config.robots_ttl_s
        if 400 <= result.status < 500:
            return ALLOW_ALL, self.config.robots_ttl_s
        return DISALLOW_ALL, self.config.robots_error_ttl_s


def _bounded_decompress(decoder: zlib._Decompress, chunk: bytes, room: int) -> bytes:
    """Decompress ``chunk`` producing at most ``room + 1`` bytes (the extra byte flags overflow)."""
    produced: list[bytes] = []
    size = 0
    data = chunk
    while data:
        part = decoder.decompress(data, max(room + 1 - size, 1))
        produced.append(part)
        size += len(part)
        if size > room:
            break
        data = decoder.unconsumed_tail
    return b"".join(produced)
