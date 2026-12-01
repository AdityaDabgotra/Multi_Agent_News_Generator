import asyncio
import json
from collections.abc import Callable
from typing import Any

import httpx
import pytest

from meridian.models import (
    CompletionRequest,
    Message,
    OpenAICompatibleAdapter,
    ProviderAuthError,
    ProviderBadRequest,
    ProviderRateLimited,
    ProviderTimeout,
    ProviderUnavailable,
)

SCHEMA = {"type": "object", "properties": {"ok": {"type": "boolean"}}}
KEY = "sk-super-secret-123"


def make_request(**kw: Any) -> CompletionRequest:
    base: dict[str, Any] = {
        "messages": (Message("system", "sys"), Message("user", "hi")),
        "model_id": "gpt-x",
        "max_tokens": 50,
        "json_schema": SCHEMA,
    }
    base.update(kw)
    return CompletionRequest(**base)


def ok_body(text: str = '{"ok": true}') -> dict[str, Any]:
    return {
        "model": "gpt-x-2026",
        "choices": [{"index": 0, "message": {"role": "assistant", "content": text}}],
        "usage": {"prompt_tokens": 9, "completion_tokens": 4},
    }


def call(
    handler: Callable[[httpx.Request], httpx.Response],
    request: CompletionRequest | None = None,
    **kw: Any,
):  # type: ignore[no-untyped-def]
    kw.setdefault("base_url", "https://api.example.test/v1/")
    adapter = OpenAICompatibleAdapter(transport=httpx.MockTransport(handler), **kw)

    async def go():  # type: ignore[no-untyped-def]
        try:
            return await adapter.complete(request or make_request())
        finally:
            await adapter.aclose()

    return asyncio.run(go())


def test_request_shape_auth_header_and_response_mapping() -> None:
    seen: dict[str, Any] = {}

    def handler(request: httpx.Request) -> httpx.Response:
        seen["url"] = str(request.url)
        seen["auth"] = request.headers.get("Authorization")
        seen["body"] = json.loads(request.content)
        return httpx.Response(200, json=ok_body())

    raw = call(handler, api_key=KEY)
    body = seen["body"]
    assert (
        seen["url"] == "https://api.example.test/v1/chat/completions"
    )  # trailing slash normalised
    assert seen["auth"] == f"Bearer {KEY}"
    assert body["model"] == "gpt-x" and body["max_tokens"] == 50 and body["stream"] is False
    assert body["response_format"]["type"] == "json_schema"
    assert body["response_format"]["json_schema"]["schema"] == SCHEMA
    assert (raw.text, raw.tokens_in, raw.tokens_out, raw.model_id) == (
        '{"ok": true}',
        9,
        4,
        "gpt-x-2026",
    )


def test_no_auth_header_without_a_key() -> None:
    seen: dict[str, Any] = {}

    def handler(request: httpx.Request) -> httpx.Response:
        seen["has_auth"] = "authorization" in request.headers
        return httpx.Response(200, json=ok_body())

    call(handler)
    assert seen["has_auth"] is False


@pytest.mark.parametrize(
    ("mode", "expected"), [("json_object", {"type": "json_object"}), ("off", None)]
)
def test_json_modes(mode: str, expected: dict[str, str] | None) -> None:
    seen: dict[str, Any] = {}

    def handler(request: httpx.Request) -> httpx.Response:
        seen["body"] = json.loads(request.content)
        return httpx.Response(200, json=ok_body())

    call(handler, json_mode=mode)
    assert seen["body"].get("response_format") == expected


@pytest.mark.parametrize(
    ("status", "cls", "retryable"),
    [
        (401, ProviderAuthError, False),
        (403, ProviderAuthError, False),
        (400, ProviderBadRequest, False),
        (429, ProviderRateLimited, True),
        (500, ProviderUnavailable, True),
        (504, ProviderTimeout, True),
    ],
)
def test_http_errors_are_mapped(status: int, cls: type, retryable: bool) -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(
            status, json={"error": {"message": "nope"}}, headers={"Retry-After": "4"}
        )

    with pytest.raises(cls) as info:
        call(handler, api_key=KEY)
    assert info.value.retryable is retryable
    if status == 429:
        assert info.value.retry_after_s == 4.0


def test_api_key_never_appears_in_errors_even_if_the_server_echoes_it() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(
            401, json={"error": {"message": f"Incorrect API key provided: {KEY}"}}
        )

    with pytest.raises(ProviderAuthError) as info:
        call(handler, api_key=KEY)
    assert KEY not in str(info.value) and "<hidden>" in str(info.value)


def test_adapter_repr_hides_the_key() -> None:
    adapter = OpenAICompatibleAdapter("https://x.test/v1", api_key=KEY)
    assert KEY not in repr(adapter) and "<hidden>" in repr(adapter)
    asyncio.run(adapter.aclose())


def test_transport_failures_are_classified_without_leaking_headers() -> None:
    def refuse(request: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError("boom")

    def slow(request: httpx.Request) -> httpx.Response:
        raise httpx.ReadTimeout("slow")

    with pytest.raises(ProviderUnavailable) as info:
        call(refuse, api_key=KEY)
    assert KEY not in str(info.value)
    with pytest.raises(ProviderTimeout):
        call(slow)


@pytest.mark.parametrize(
    "response",
    [
        httpx.Response(200, text="not json"),
        httpx.Response(200, json={"choices": []}),
        httpx.Response(200, json={"choices": [{"message": {"content": None}}]}),
        httpx.Response(200, json={}),
    ],
)
def test_malformed_success_is_retryable_unavailable(response: httpx.Response) -> None:
    with pytest.raises(ProviderUnavailable, match="malformed"):
        call(lambda r: response)


def test_usage_falls_back_to_estimates() -> None:
    body = {"choices": [{"message": {"content": "abcdefgh"}}]}
    raw = call(lambda r: httpx.Response(200, json=body))
    assert raw.tokens_out == 2 and raw.tokens_in >= 1 and raw.model_id == "gpt-x"
