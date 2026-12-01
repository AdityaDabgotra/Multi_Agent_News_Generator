import httpx
import pytest

from meridian.models import (
    ProviderAuthError,
    ProviderBadRequest,
    ProviderRateLimited,
    ProviderTimeout,
    ProviderUnavailable,
)
from meridian.models.adapters.http_errors import (
    clip,
    error_detail,
    map_status,
    map_transport_error,
    parse_retry_after,
)


@pytest.mark.parametrize(
    ("value", "expected"),
    [
        ("5", 5.0),
        ("0", 0.0),
        (" 2.5 ", 2.5),
        ("-1", None),
        ("abc", None),
        (None, None),
        ("", None),
        ("Wed, 21 Oct 2015 07:28:00 GMT", None),
    ],
)
def test_parse_retry_after(value: str | None, expected: float | None) -> None:
    assert parse_retry_after(value) == expected


@pytest.mark.parametrize(
    ("status", "cls", "retryable"),
    [
        (400, ProviderBadRequest, False),
        (404, ProviderBadRequest, False),
        (401, ProviderAuthError, False),
        (403, ProviderAuthError, False),
        (408, ProviderTimeout, True),
        (504, ProviderTimeout, True),
        (429, ProviderRateLimited, True),
        (500, ProviderUnavailable, True),
        (503, ProviderUnavailable, True),
    ],
)
def test_status_mapping(status: int, cls: type, retryable: bool) -> None:
    error = map_status(status, "detail", provider="P", retry_after_s=3.0)
    assert type(error) is cls
    assert error.retryable is retryable
    assert f"HTTP {status}" in str(error)


def test_retry_after_is_carried_on_retryable_errors() -> None:
    assert map_status(429, "x", provider="P", retry_after_s=7.0).retry_after_s == 7.0


def test_auth_and_bad_request_do_not_count_against_breaker() -> None:
    assert map_status(401, "x", provider="P").counts_against_breaker is False
    assert map_status(400, "x", provider="P").counts_against_breaker is False
    assert map_status(500, "x", provider="P").counts_against_breaker is True


def test_clip_collapses_whitespace_and_limits_length() -> None:
    assert clip("a   b\n c") == "a b c"
    assert len(clip("x" * 1000)) == 300 and clip("x" * 1000).endswith("...")


def test_transport_errors_are_classified_and_name_only_the_exception_type() -> None:
    timeout = map_transport_error(httpx.ReadTimeout("secret details"), provider="P", url="http://u")
    assert isinstance(timeout, ProviderTimeout) and "secret details" not in str(timeout)
    refused = map_transport_error(httpx.ConnectError("secret"), provider="P", url="http://u")
    assert isinstance(refused, ProviderUnavailable) and "ConnectError" in str(refused)


def test_error_detail_formats() -> None:
    assert (
        error_detail(httpx.Response(404, json={"error": "model 'x' not found"}))
        == "model 'x' not found"
    )
    assert (
        error_detail(httpx.Response(400, json={"error": {"message": "bad field"}})) == "bad field"
    )
    assert error_detail(httpx.Response(500, text="plain failure")) == "plain failure"
    assert "oops" in error_detail(httpx.Response(500, json={"other": "oops"}))
