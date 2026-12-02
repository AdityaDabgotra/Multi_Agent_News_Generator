"""Errors raised by adapters and the router."""

from __future__ import annotations

from meridian.core.errors import MeridianError
from meridian.schemas.agents import FailureCode


class ProviderError(MeridianError):
    """A provider call failed. ``retryable`` says whether trying again can help."""

    retryable: bool = False
    counts_against_breaker: bool = True
    code: FailureCode = FailureCode.PROVIDER_DOWN

    def __init__(self, message: str, *, retry_after_s: float | None = None) -> None:
        super().__init__(message)
        self.retry_after_s = retry_after_s


class ProviderUnavailable(ProviderError):
    retryable = True
    code = FailureCode.PROVIDER_DOWN


class ProviderTimeout(ProviderError):
    retryable = True
    code = FailureCode.TIMEOUT


class ProviderRateLimited(ProviderError):
    retryable = True
    code = FailureCode.RATE_LIMIT


class ProviderBadRequest(ProviderError):
    """Our request was rejected. Retrying cannot help and it is not the provider's health."""

    retryable = False
    counts_against_breaker = False
    code = FailureCode.INTERNAL


class ProviderAuthError(ProviderBadRequest):
    """Credentials were rejected (HTTP 401/403). Not retryable: fix the API key."""


class OutputParseError(MeridianError):
    """The model's text could not be turned into JSON."""


class RouterError(MeridianError):
    """No model in the chain could produce a valid result."""

    def __init__(
        self,
        code: FailureCode,
        message: str,
        *,
        retryable: bool = False,
        last_output: str | None = None,
    ) -> None:
        super().__init__(message)
        self.code = code
        self.retryable = retryable
        self.last_output = last_output  # clipped raw model text, for debugging only
