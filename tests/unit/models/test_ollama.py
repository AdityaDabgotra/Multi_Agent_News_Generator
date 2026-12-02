"""Ollama adapter tests: simulated responses (MockTransport) plus a REAL local HTTP server.

No internet access is used. The real-server tests bind 127.0.0.1 on a random free port.
"""

import asyncio
import json
import socket
import threading
import time
from collections.abc import Callable, Iterator
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import Any

import httpx
import pytest

from meridian.models import (
    CompletionRequest,
    Message,
    OllamaAdapter,
    ProviderBadRequest,
    ProviderRateLimited,
    ProviderTimeout,
    ProviderUnavailable,
)

SCHEMA = {"type": "object", "properties": {"ok": {"type": "boolean"}}}


def make_request(**kw: Any) -> CompletionRequest:
    base: dict[str, Any] = {
        "messages": (Message("system", "sys"), Message("user", "hello world")),
        "model_id": "qwen3:4b",
        "max_tokens": 77,
        "temperature": 0.0,
        "json_schema": SCHEMA,
    }
    base.update(kw)
    return CompletionRequest(**base)


def ok_body(text: str = '{"ok": true}', **extra: Any) -> dict[str, Any]:
    body: dict[str, Any] = {
        "model": "qwen3:4b",
        "message": {"role": "assistant", "content": text},
        "done": True,
        "prompt_eval_count": 12,
        "eval_count": 5,
    }
    body.update(extra)
    return body


def call(
    handler: Callable[[httpx.Request], httpx.Response],
    request: CompletionRequest | None = None,
    **kw: Any,
):  # type: ignore[no-untyped-def]
    adapter = OllamaAdapter(transport=httpx.MockTransport(handler), **kw)

    async def go():  # type: ignore[no-untyped-def]
        try:
            return await adapter.complete(request or make_request())
        finally:
            await adapter.aclose()

    return asyncio.run(go())


def test_request_shape_and_response_mapping() -> None:
    seen: dict[str, Any] = {}

    def handler(request: httpx.Request) -> httpx.Response:
        seen["url"] = str(request.url)
        seen["body"] = json.loads(request.content)
        seen["timeout"] = request.extensions["timeout"]
        return httpx.Response(200, json=ok_body())

    raw = call(handler)
    body = seen["body"]
    assert seen["url"] == "http://localhost:11434/api/chat"
    assert body["model"] == "qwen3:4b" and body["stream"] is False
    assert body["messages"] == [
        {"role": "system", "content": "sys"},
        {"role": "user", "content": "hello world"},
    ]
    assert body["format"] == SCHEMA
    assert body["options"] == {"temperature": 0.0, "num_predict": 77, "num_ctx": 8192}
    assert "think" not in body and "keep_alive" not in body
    assert seen["timeout"]["read"] == 300.0  # adapter default when the request has none
    assert (raw.text, raw.tokens_in, raw.tokens_out, raw.model_id) == (
        '{"ok": true}',
        12,
        5,
        "qwen3:4b",
    )
    assert raw.latency_ms >= 0


def test_request_timeout_overrides_adapter_default() -> None:
    seen: dict[str, Any] = {}

    def handler(request: httpx.Request) -> httpx.Response:
        seen["timeout"] = request.extensions["timeout"]
        return httpx.Response(200, json=ok_body())

    call(handler, make_request(timeout_s=12.5))
    assert seen["timeout"]["read"] == 12.5


def test_optional_settings_are_sent_only_when_configured() -> None:
    seen: dict[str, Any] = {}

    def handler(request: httpx.Request) -> httpx.Response:
        seen["body"] = json.loads(request.content)
        return httpx.Response(200, json=ok_body())

    call(handler, think=False, keep_alive="10m", num_ctx=4096)
    assert seen["body"]["think"] is False
    assert seen["body"]["keep_alive"] == "10m"
    assert seen["body"]["options"]["num_ctx"] == 4096


@pytest.mark.parametrize(("mode", "expected"), [("json", "json"), ("off", None)])
def test_json_modes(mode: str, expected: str | None) -> None:
    seen: dict[str, Any] = {}

    def handler(request: httpx.Request) -> httpx.Response:
        seen["body"] = json.loads(request.content)
        return httpx.Response(200, json=ok_body())

    call(handler, json_mode=mode)
    assert seen["body"].get("format") == expected


def test_num_ctx_can_be_left_to_the_server() -> None:
    seen: dict[str, Any] = {}

    def handler(request: httpx.Request) -> httpx.Response:
        seen["body"] = json.loads(request.content)
        return httpx.Response(200, json=ok_body())

    call(handler, num_ctx=None)
    assert "num_ctx" not in seen["body"]["options"]


def test_token_counts_fall_back_to_estimates_when_missing() -> None:
    body = {"model": "m", "message": {"role": "assistant", "content": "abcdefgh"}, "done": True}
    raw = call(lambda r: httpx.Response(200, json=body))
    assert raw.tokens_in >= 1 and raw.tokens_out == 2


def test_missing_model_gives_actionable_bad_request() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(404, json={"error": "model 'qwen3:4b' not found"})

    with pytest.raises(ProviderBadRequest) as info:
        call(handler)
    assert "ollama pull qwen3:4b" in str(info.value) and info.value.retryable is False


@pytest.mark.parametrize(
    ("status", "cls"),
    [
        (500, ProviderUnavailable),
        (503, ProviderUnavailable),
        (429, ProviderRateLimited),
        (400, ProviderBadRequest),
    ],
)
def test_http_errors_are_mapped(status: int, cls: type) -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(status, json={"error": "boom"}, headers={"Retry-After": "7"})

    with pytest.raises(cls) as info:
        call(handler)
    if cls is ProviderRateLimited:
        assert info.value.retry_after_s == 7.0


@pytest.mark.parametrize(
    "response",
    [
        httpx.Response(200, text="not json"),
        httpx.Response(200, json={"message": {}}),
        httpx.Response(200, json={"message": {"content": 5}}),
        httpx.Response(200, json=[1]),
    ],
)
def test_malformed_success_responses_are_retryable_unavailable(response: httpx.Response) -> None:
    with pytest.raises(ProviderUnavailable) as info:
        call(lambda r: response)
    assert "malformed" in str(info.value)


def test_connection_failure_mentions_ollama_and_is_retryable() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError("refused")

    with pytest.raises(ProviderUnavailable) as info:
        call(handler)
    assert "ollama serve" in str(info.value) and info.value.retryable is True


def test_timeout_maps_to_provider_timeout() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        raise httpx.ReadTimeout("slow")

    with pytest.raises(ProviderTimeout):
        call(handler)


# ---- real sockets: a tiny local HTTP server imitating Ollama --------------------------------


class _Server(ThreadingHTTPServer):
    daemon_threads = True
    last_body: dict[str, Any]
    mode: str = "ok"


class _Handler(BaseHTTPRequestHandler):
    server: _Server

    def log_message(self, *args: Any) -> None:  # keep test output clean
        return

    def do_POST(self) -> None:  # noqa: N802
        length = int(self.headers.get("Content-Length", "0"))
        self.server.last_body = json.loads(self.rfile.read(length))
        mode = self.server.mode
        if mode == "slow":
            time.sleep(1.5)
        status, payload = 200, ok_body()
        if mode == "missing":
            status, payload = 404, {"error": "model 'qwen3:4b' not found"}
        elif mode == "error":
            status, payload = 500, {"error": "server exploded"}
        data = json.dumps(payload).encode()
        try:
            self.send_response(status)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(data)))
            self.end_headers()
            self.wfile.write(data)
        except (BrokenPipeError, ConnectionResetError):
            pass


@pytest.fixture
def server() -> Iterator[_Server]:
    srv = _Server(("127.0.0.1", 0), _Handler)
    srv.last_body = {}
    thread = threading.Thread(target=srv.serve_forever, daemon=True)
    thread.start()
    yield srv
    srv.shutdown()
    srv.server_close()


def real_call(port: int, request: CompletionRequest | None = None, **kw: Any):  # type: ignore[no-untyped-def]
    adapter = OllamaAdapter(f"http://127.0.0.1:{port}", **kw)

    async def go():  # type: ignore[no-untyped-def]
        try:
            return await adapter.complete(request or make_request())
        finally:
            await adapter.aclose()

    return asyncio.run(go())


def test_real_socket_success(server: _Server) -> None:
    raw = real_call(server.server_address[1])
    assert raw.text == '{"ok": true}' and raw.tokens_out == 5
    assert server.last_body["model"] == "qwen3:4b" and server.last_body["format"] == SCHEMA


def test_real_socket_http_errors(server: _Server) -> None:
    port = server.server_address[1]
    server.mode = "missing"
    with pytest.raises(ProviderBadRequest, match="ollama pull"):
        real_call(port)
    server.mode = "error"
    with pytest.raises(ProviderUnavailable, match="HTTP 500"):
        real_call(port)


def test_real_socket_timeout(server: _Server) -> None:
    server.mode = "slow"
    with pytest.raises(ProviderTimeout):
        real_call(server.server_address[1], make_request(timeout_s=0.3))


def test_real_socket_connection_refused() -> None:
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        port = sock.getsockname()[1]  # free port with nothing listening once closed
    with pytest.raises(ProviderUnavailable, match="ollama serve"):
        real_call(port)


def test_chat_raw_returns_error_responses_instead_of_raising() -> None:
    adapter = OllamaAdapter(
        transport=httpx.MockTransport(lambda r: httpx.Response(500, text="boom"))
    )

    async def go() -> tuple[httpx.Response, int]:
        try:
            return await adapter.chat_raw(make_request())
        finally:
            await adapter.aclose()

    response, elapsed_ms = asyncio.run(go())
    assert response.status_code == 500 and response.text == "boom" and elapsed_ms >= 0


def test_server_version_and_model_listing() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path == "/api/version":
            return httpx.Response(200, json={"version": "0.9.9"})
        return httpx.Response(
            200, json={"models": [{"name": "a:1"}, {"name": "b:latest"}, {"x": 1}]}
        )

    adapter = OllamaAdapter(transport=httpx.MockTransport(handler))

    async def go() -> tuple[str, list[str]]:
        try:
            return await adapter.server_version(), await adapter.list_models()
        finally:
            await adapter.aclose()

    assert asyncio.run(go()) == ("0.9.9", ["a:1", "b:latest"])


@pytest.mark.parametrize(
    ("response", "cls"),
    [
        (httpx.Response(500, json={"error": "x"}), ProviderUnavailable),
        (httpx.Response(200, text="not json"), ProviderUnavailable),
    ],
)
def test_server_info_errors_are_mapped(response: httpx.Response, cls: type) -> None:
    adapter = OllamaAdapter(transport=httpx.MockTransport(lambda r: response))

    async def go() -> str:
        try:
            return await adapter.server_version()
        finally:
            await adapter.aclose()

    with pytest.raises(cls):
        asyncio.run(go())


def test_server_info_connection_error_mentions_ollama() -> None:
    def refuse(request: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError("refused")

    adapter = OllamaAdapter(transport=httpx.MockTransport(refuse))

    async def go() -> list[str]:
        try:
            return await adapter.list_models()
        finally:
            await adapter.aclose()

    with pytest.raises(ProviderUnavailable, match="cannot reach"):
        asyncio.run(go())


def test_payload_is_public_and_matches_what_is_sent() -> None:
    adapter = OllamaAdapter(think=False)
    body = adapter.payload(make_request())
    assert body["think"] is False and body["options"]["num_predict"] == 77
    asyncio.run(adapter.aclose())
