"""Search errors. Every failure carries a stable machine-readable ``code``."""

from __future__ import annotations

from meridian.core.errors import MeridianError

AUTH = "search_auth"
RATE_LIMITED = "search_rate_limited"
UNAVAILABLE = "search_unavailable"
TIMEOUT = "search_timeout"
BAD_RESPONSE = "search_bad_response"
FORMAT_DISABLED = "search_format_disabled"
FIXTURE_MISS = "search_fixture_miss"
BAD_QUERY = "search_bad_query"
QUOTA = "search_quota_exhausted"


class SearchError(MeridianError):
    """A search provider call failed. ``retryable`` says whether trying again later may work."""

    def __init__(
        self,
        code: str,
        detail: str,
        *,
        retryable: bool = False,
        retry_after_s: float | None = None,
    ) -> None:
        super().__init__(f"{code}: {detail}")
        self.code = code
        self.detail = detail
        self.retryable = retryable
        self.retry_after_s = retry_after_s
