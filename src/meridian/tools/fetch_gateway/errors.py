"""Fetch gateway errors. Every failure carries a stable machine-readable ``code``."""

from __future__ import annotations

from meridian.core.errors import MeridianError

# Codes beyond the SSRF reasons in ``meridian.security.BlockReason`` (those are reused as codes).
ROBOTS_DISALLOWED = "robots_disallowed"
ROBOTS_UNAVAILABLE = "robots_unavailable"
CRAWL_DELAY_TOO_LONG = "crawl_delay_too_long"
TOO_MANY_REDIRECTS = "too_many_redirects"
REDIRECT_DOWNGRADE = "redirect_downgrade"
BAD_REDIRECT = "bad_redirect"
CONTENT_TYPE_NOT_ALLOWED = "content_type_not_allowed"
RESPONSE_TOO_LARGE = "response_too_large"
UNSUPPORTED_ENCODING = "unsupported_content_encoding"
BAD_ENCODING = "bad_content_encoding"
DNS_FAILED = "dns_failed"
TIMEOUT = "timeout"
CONNECT_FAILED = "connect_failed"
HTTP_ERROR = "http_error"


class FetchError(MeridianError):
    """Base class. ``retryable`` says whether trying the same URL again later could succeed."""

    def __init__(
        self,
        code: str,
        detail: str,
        *,
        retryable: bool = False,
        status: int | None = None,
        retry_after_s: float | None = None,
    ) -> None:
        super().__init__(f"{code}: {detail}")
        self.code = code
        self.detail = detail
        self.retryable = retryable
        self.status = status
        self.retry_after_s = retry_after_s


class FetchBlocked(FetchError):
    """Refused by policy (SSRF, robots, size, type, redirects). Never retryable as-is."""


class FetchTransportError(FetchError):
    """DNS, connection or timeout failure. Retryable."""

    def __init__(self, code: str, detail: str) -> None:
        super().__init__(code, detail, retryable=True)


class FetchHttpError(FetchError):
    """The server answered with a non-success status."""
