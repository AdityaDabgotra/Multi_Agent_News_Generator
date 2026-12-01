"""Shared mapping from HTTP/transport failures to Provider* errors."""

from __future__ import annotations

import httpx

from meridian.models.errors import (
    ProviderAuthError,
    ProviderBadRequest,
    ProviderError,
    ProviderRateLimited,
    ProviderTimeout,
    ProviderUnavailable,
)

_DETAIL_LIMIT = 300


def parse_retry_after(value: str | None) -> float | None:
    """Parse a ``Retry-After`` header given in seconds. HTTP-date forms are ignored (None)."""
    if not value:
        return None
    try:
        seconds = float(value.strip())
    except ValueError:
        return None
    return seconds if seconds >= 0 else None


def clip(text: str, limit: int = _DETAIL_LIMIT) -> str:
    text = " ".join(text.split())
    return text if len(text) <= limit else text[: limit - 3] + "..."


def map_status(
    status: int, detail: str, *, provider: str, retry_after_s: float | None = None
) -> ProviderError:
    """Translate an HTTP error status into the right (retryable or not) provider error."""
    message = f"{provider} returned HTTP {status}: {clip(detail)}"
    if status in (401, 403):
        return ProviderAuthError(message)
    if status in (408, 504):
        return ProviderTimeout(message, retry_after_s=retry_after_s)
    if status == 429:
        return ProviderRateLimited(message, retry_after_s=retry_after_s)
    if status >= 500:
        return ProviderUnavailable(message, retry_after_s=retry_after_s)
    return ProviderBadRequest(message)


def map_transport_error(exc: httpx.RequestError, *, provider: str, url: str) -> ProviderError:
    """Translate a connection-level failure (never includes headers or request bodies)."""
    if isinstance(exc, httpx.TimeoutException):
        return ProviderTimeout(f"{provider} timed out ({type(exc).__name__}) at {url}")
    return ProviderUnavailable(f"cannot reach {provider} at {url} ({type(exc).__name__})")


def error_detail(response: httpx.Response) -> str:
    """Best-effort human-readable error text from an error response."""
    try:
        data = response.json()
    except ValueError:
        return response.text
    if isinstance(data, dict):
        error = data.get("error")
        if isinstance(error, dict):
            return str(error.get("message") or error)
        if error:
            return str(error)
    return response.text
