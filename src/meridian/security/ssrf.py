"""SSRF guard: pure policy for URLs and IP addresses. No sockets, no HTTP, no DNS.

The fetch gateway (``meridian.tools.fetch_gateway``) is the only code that talks to the network;
it calls these functions before every request and on every redirect hop. Keeping the policy pure
means every rule here is unit-testable with plain strings.

What is blocked and why (blueprint section 12, NFR-SEC-01):

* schemes other than http/https (``file:``, ``gopher:``, ``ftp:``, ``data:`` ...);
* credentials in the URL (``user:pass@host``; also the classic ``https://good.com@evil.com``);
* non-default ports (internal services listen elsewhere; default allow-list is 80 and 443);
* control characters, whitespace and backslashes (parser-differential and header-injection tricks);
* hosts that are not plain ASCII hostnames after IDNA, percent-encoded hosts, IPv6 zone ids;
* ambiguous numeric hosts that the OS resolver would accept but Python's ``ipaddress`` rejects
  (``2130706433``, ``0x7f.1``, ``0177.0.0.1``, ``127.1``): all blocked, only strict dotted
  quads pass;
* names that are local by convention (``localhost``, ``*.localhost``, ``*.local``, ``*.internal``,
  ``*.home.arpa``, cloud metadata names);
* every address that is not globally routable: loopback, private, link-local (cloud metadata
  169.254.169.254), carrier-grade NAT, multicast, reserved, documentation, unspecified, plus IPv6
  forms that embed an IPv4 address (IPv4-mapped, 6to4, Teredo, NAT64) whose embedded address is
  itself blocked.

Resolution results are validated as a SET: if any returned address is blocked the host is blocked
(an attacker can publish one public and one private record).
"""

from __future__ import annotations

import ipaddress
import re
from collections.abc import Iterable
from dataclasses import dataclass, field
from enum import StrEnum
from urllib.parse import urlsplit

IPAddress = ipaddress.IPv4Address | ipaddress.IPv6Address


class BlockReason(StrEnum):
    """Machine-readable reasons a URL, host or address was refused."""

    BAD_URL = "bad_url"
    SCHEME_NOT_ALLOWED = "scheme_not_allowed"
    CREDENTIALS_IN_URL = "credentials_in_url"
    PORT_NOT_ALLOWED = "port_not_allowed"
    BAD_HOST = "bad_host"
    AMBIGUOUS_IP_FORM = "ambiguous_ip_form"
    HOST_DENIED = "host_denied"
    HOST_NOT_ALLOWED = "host_not_allowed"
    PRIVATE_ADDRESS = "private_address"
    NO_ADDRESS = "no_address"


class UrlBlocked(Exception):  # noqa: N818  (a verdict, not a failure; the name reads better)
    """A URL, host or address violates the SSRF policy."""

    def __init__(self, reason: BlockReason, detail: str) -> None:
        super().__init__(f"{reason.value}: {detail}")
        self.reason = reason
        self.detail = detail


DEFAULT_DENIED_SUFFIXES: tuple[str, ...] = (
    "localhost",
    "local",
    "localdomain",
    "internal",
    "home.arpa",
    "lan",
    "intranet",
    "corp",
    "private",
)
DEFAULT_DENIED_HOSTS: tuple[str, ...] = (
    "metadata.google.internal",
    "metadata.goog",
    "instance-data",
    "kubernetes.default.svc",
)


@dataclass(frozen=True)
class UrlPolicy:
    allowed_schemes: tuple[str, ...] = ("https", "http")
    allowed_ports: tuple[int, ...] = (80, 443)
    max_url_length: int = 2048
    denied_suffixes: tuple[str, ...] = DEFAULT_DENIED_SUFFIXES
    denied_hosts: tuple[str, ...] = DEFAULT_DENIED_HOSTS
    allowed_domains: tuple[str, ...] | None = None  # None: any public host; else exact/subdomain
    extra_denied_networks: tuple[str, ...] = field(default_factory=tuple)


@dataclass(frozen=True)
class CheckedUrl:
    """A URL that passed the static policy. ``host`` is lowercase ASCII (IDNA) or an IP literal."""

    url: str  # normalized, fragment removed
    scheme: str
    host: str
    port: int
    path_and_query: str
    ip_literal: IPAddress | None

    @property
    def origin(self) -> str:
        default = 443 if self.scheme == "https" else 80
        host = (
            f"[{self.host}]"
            if self.ip_literal is not None and self.ip_literal.version == 6
            else self.host
        )
        return f"{self.scheme}://{host}" + ("" if self.port == default else f":{self.port}")


_CONTROL_OR_SPACE = re.compile(r"[\x00-\x20\x7f-\x9f\\]")
_LABEL = re.compile(r"^[a-z0-9]([a-z0-9-]{0,61}[a-z0-9])?$")
_NUMERIC_LABEL = re.compile(r"^(0x[0-9a-f]*|[0-9]+)$")


def _strict_dotted_quad(host: str) -> ipaddress.IPv4Address | None:
    parts = host.split(".")
    if len(parts) != 4 or any(not p.isdigit() or (len(p) > 1 and p[0] == "0") for p in parts):
        return None
    try:
        return ipaddress.IPv4Address(host)
    except ValueError:
        return None


_NAT64 = ipaddress.ip_network("64:ff9b::/96")
_NAT64_LOCAL = ipaddress.ip_network("64:ff9b:1::/48")
_SIXTOFOUR = ipaddress.ip_network("2002::/16")
_TEREDO = ipaddress.ip_network("2001::/32")


def _wrapped_ipv4(ip: ipaddress.IPv6Address) -> list[ipaddress.IPv4Address] | None:
    """IPv4 addresses carried inside a transition-mechanism IPv6 address (None: not such a form)."""
    if ip in _SIXTOFOUR and ip.sixtofour is not None:
        return [ip.sixtofour]
    if ip in _TEREDO and ip.teredo is not None:
        return list(ip.teredo)  # (server, client)
    if ip in _NAT64:
        return [ipaddress.IPv4Address(ip.packed[12:])]
    return None


def blocked_address_reason(ip: IPAddress, policy: UrlPolicy | None = None) -> str | None:
    """Why ``ip`` must not be contacted, or None if it is a public unicast address.

    The rules are written out explicitly instead of relying on ``ipaddress.is_global`` for IPv6
    forms, because Python versions classify the transition ranges differently (3.12 and 3.13
    disagree about IPv4-mapped addresses, for example).
    """
    policy = policy or UrlPolicy()
    for network in policy.extra_denied_networks:
        parsed = ipaddress.ip_network(network, strict=False)
        if ip.version == parsed.version and ip in parsed:
            return f"{ip} is inside the denied network {network}"
    if isinstance(ip, ipaddress.IPv6Address):
        if ip.ipv4_mapped is not None:
            return f"{ip} is an IPv4-mapped IPv6 address (never returned by real DNS)"
        if ip.packed[:12] == bytes(12) and ip.packed[12:] not in (bytes(4), b"\x00\x00\x00\x01"):
            return f"{ip} is a deprecated IPv4-compatible IPv6 address"
        if ip in _NAT64_LOCAL:
            return f"{ip} is in the local-use NAT64 range"
        wrapped = _wrapped_ipv4(ip)
        if wrapped is not None:  # judged only by the address(es) it carries
            for inner in wrapped:
                reason = blocked_address_reason(inner, policy)
                if reason is not None:
                    return f"{ip} carries {inner}: {reason}"
            return None
    if ip.is_loopback:
        return f"{ip} is a loopback address"
    if ip.is_link_local:
        return f"{ip} is a link-local address (cloud metadata lives here)"
    if ip.is_private:
        return f"{ip} is a private address"
    if ip.is_multicast:
        return f"{ip} is a multicast address"
    if ip.is_unspecified:
        return f"{ip} is the unspecified address"
    if ip.is_reserved:
        return f"{ip} is a reserved address"
    if not ip.is_global:
        return f"{ip} is not globally routable (shared, benchmarking or documentation range)"
    return None


def validate_resolved(
    host: str, addresses: Iterable[str], policy: UrlPolicy | None = None
) -> list[IPAddress]:
    """Validate DNS results as a set; return the parsed addresses or raise ``UrlBlocked``."""
    parsed: list[IPAddress] = []
    for text in addresses:
        try:
            parsed.append(ipaddress.ip_address(text.split("%", 1)[0]))
        except ValueError as exc:
            raise UrlBlocked(BlockReason.BAD_HOST, f"{host} resolved to a non-IP value") from exc
    if not parsed:
        raise UrlBlocked(BlockReason.NO_ADDRESS, f"{host} did not resolve to any address")
    for ip in parsed:
        reason = blocked_address_reason(ip, policy)
        if reason is not None:
            raise UrlBlocked(BlockReason.PRIVATE_ADDRESS, f"{host}: {reason}")
    return parsed


def _normalize_host(raw_host: str) -> tuple[str, IPAddress | None]:
    if not raw_host:
        raise UrlBlocked(BlockReason.BAD_HOST, "empty host")
    if raw_host.startswith("["):  # IPv6 literal
        inner = raw_host[1:-1] if raw_host.endswith("]") else raw_host[1:]
        if "%" in inner:
            raise UrlBlocked(BlockReason.BAD_HOST, "IPv6 zone identifiers are not allowed")
        try:
            return str(ipaddress.IPv6Address(inner)), ipaddress.IPv6Address(inner)
        except ValueError as exc:
            raise UrlBlocked(BlockReason.BAD_HOST, f"invalid IPv6 literal {raw_host!r}") from exc
    if "%" in raw_host or ":" in raw_host:
        raise UrlBlocked(BlockReason.BAD_HOST, "percent-encoding or stray colon in host")
    host = raw_host.rstrip(".")
    try:
        host = host.encode("idna").decode("ascii")
    except UnicodeError as exc:
        raise UrlBlocked(BlockReason.BAD_HOST, f"host {raw_host!r} is not valid IDNA") from exc
    host = host.lower()
    labels = host.split(".")
    if len(host) > 253 or any(not _LABEL.match(label) for label in labels):
        raise UrlBlocked(BlockReason.BAD_HOST, f"host {raw_host!r} is not a valid hostname")
    if _NUMERIC_LABEL.match(labels[-1]):  # a TLD is never numeric: this is an IP in disguise
        quad = _strict_dotted_quad(host)
        if quad is None:
            raise UrlBlocked(
                BlockReason.AMBIGUOUS_IP_FORM,
                f"{raw_host!r} is a numeric host in a non-standard form "
                "(decimal, hex, octal or short)",
            )
        return str(quad), quad
    return host, None


def _suffix_match(host: str, suffix: str) -> bool:
    return host == suffix or host.endswith("." + suffix)


def validate_url(url: str, policy: UrlPolicy | None = None) -> CheckedUrl:
    """Static (no-DNS) validation. Raises ``UrlBlocked``; returns a normalized ``CheckedUrl``."""
    policy = policy or UrlPolicy()
    if not isinstance(url, str) or not url.strip():
        raise UrlBlocked(BlockReason.BAD_URL, "empty URL")
    if len(url) > policy.max_url_length:
        raise UrlBlocked(BlockReason.BAD_URL, f"URL longer than {policy.max_url_length} characters")
    if _CONTROL_OR_SPACE.search(url):
        raise UrlBlocked(BlockReason.BAD_URL, "control characters, spaces or backslashes in URL")
    try:
        parts = urlsplit(url)
        port = parts.port
    except ValueError as exc:
        raise UrlBlocked(BlockReason.BAD_URL, f"unparseable URL ({exc})") from exc
    scheme = parts.scheme.lower()
    if scheme not in policy.allowed_schemes:
        raise UrlBlocked(BlockReason.SCHEME_NOT_ALLOWED, f"scheme {scheme!r} is not allowed")
    if "@" in parts.netloc or parts.username is not None or parts.password is not None:
        raise UrlBlocked(
            BlockReason.CREDENTIALS_IN_URL, "credentials (or '@') in the authority part"
        )
    raw_host = parts.netloc.rsplit(":", 1)[0] if port is not None else parts.netloc
    if parts.netloc.startswith("[") and "]" in parts.netloc:
        raw_host = parts.netloc[: parts.netloc.index("]") + 1]
    host, ip_literal = _normalize_host(raw_host)
    effective_port = port if port is not None else (443 if scheme == "https" else 80)
    if effective_port not in policy.allowed_ports:
        raise UrlBlocked(BlockReason.PORT_NOT_ALLOWED, f"port {effective_port} is not allowed")
    if ip_literal is not None:
        reason = blocked_address_reason(ip_literal, policy)
        if reason is not None:
            raise UrlBlocked(BlockReason.PRIVATE_ADDRESS, reason)
    else:
        if host in policy.denied_hosts or any(
            _suffix_match(host, s) for s in policy.denied_suffixes
        ):
            raise UrlBlocked(BlockReason.HOST_DENIED, f"{host} is a local or internal name")
        if "." not in host:
            raise UrlBlocked(BlockReason.HOST_DENIED, f"{host} is a single-label (intranet) name")
    if policy.allowed_domains is not None and not any(
        _suffix_match(host, d.lower()) for d in policy.allowed_domains
    ):
        raise UrlBlocked(BlockReason.HOST_NOT_ALLOWED, f"{host} is not in the allowed domain list")
    path = parts.path or "/"
    path_and_query = path + (f"?{parts.query}" if parts.query else "")
    shown = f"[{host}]" if ip_literal is not None and ip_literal.version == 6 else host
    default = 443 if scheme == "https" else 80
    netloc = shown if effective_port == default else f"{shown}:{effective_port}"
    return CheckedUrl(
        url=f"{scheme}://{netloc}{path_and_query}",
        scheme=scheme,
        host=host,
        port=effective_port,
        path_and_query=path_and_query,
        ip_literal=ip_literal,
    )
