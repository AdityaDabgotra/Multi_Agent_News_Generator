"""Adapter for a local Ollama server (``POST /api/chat``).

Structured output uses Ollama's ``format`` field: ``"schema"`` sends the JSON schema (the server
constrains decoding), ``"json"`` asks for generic JSON, ``"off"`` sends nothing. The router still
validates and repairs the result, so a model that ignores the constraint is handled.
"""

from __future__ import annotations

import time
from typing import Any, Literal

import httpx

from meridian.models.adapters.http_errors import (
    clip,
    error_detail,
    map_status,
    map_transport_error,
    parse_retry_after,
)
from meridian.models.errors import ProviderBadRequest, ProviderUnavailable
from meridian.models.types import CompletionRequest, RawCompletion

JsonMode = Literal["schema", "json", "off"]


class OllamaAdapter:
    def __init__(
        self,
        base_url: str = "http://localhost:11434",
        *,
        json_mode: JsonMode = "schema",
        num_ctx: int | None = 8192,
        think: bool | None = None,
        keep_alive: str | None = None,
        timeout_s: float = 300.0,
        transport: httpx.AsyncBaseTransport | None = None,
    ) -> None:
        self._base = base_url.rstrip("/")
        self._json_mode = json_mode
        self._num_ctx = num_ctx
        self._think = think
        self._keep_alive = keep_alive
        self._timeout_s = timeout_s
        self._client = httpx.AsyncClient(
            transport=transport, trust_env=False, follow_redirects=False
        )

    async def aclose(self) -> None:
        await self._client.aclose()

    def payload(self, request: CompletionRequest) -> dict[str, Any]:
        options: dict[str, Any] = {
            "temperature": request.temperature,
            "num_predict": request.max_tokens,
        }
        if self._num_ctx is not None:
            options["num_ctx"] = self._num_ctx
        payload: dict[str, Any] = {
            "model": request.model_id,
            "messages": [{"role": m.role, "content": m.content} for m in request.messages],
            "stream": False,
            "options": options,
        }
        if self._json_mode == "schema" and request.json_schema is not None:
            payload["format"] = request.json_schema
        elif self._json_mode == "json":
            payload["format"] = "json"
        if self._think is not None:
            payload["think"] = self._think
        if self._keep_alive is not None:
            payload["keep_alive"] = self._keep_alive
        return payload

    async def chat_raw(self, request: CompletionRequest) -> tuple[httpx.Response, int]:
        """POST the chat request and return (response, elapsed_ms) whatever the HTTP status.

        Transport failures are mapped to Provider* errors. Used by ``complete`` and by the
        diagnostic CLI, which needs to see the raw server answer.
        """
        url = f"{self._base}/api/chat"
        timeout = request.timeout_s if request.timeout_s is not None else self._timeout_s
        started = time.perf_counter()
        try:
            response = await self._client.post(url, json=self.payload(request), timeout=timeout)
        except httpx.RequestError as exc:
            error = map_transport_error(exc, provider="Ollama", url=url)
            if isinstance(error, ProviderUnavailable):
                raise ProviderUnavailable(f"{error} - is Ollama running (`ollama serve`)?") from exc
            raise error from exc
        return response, int((time.perf_counter() - started) * 1000)

    async def server_version(self) -> str:
        """The Ollama server version (``GET /api/version``)."""
        data = await self._get_json("/api/version")
        return str(data.get("version", "unknown")) if isinstance(data, dict) else "unknown"

    async def list_models(self) -> list[str]:
        """Names of the models downloaded on the server (``GET /api/tags``)."""
        data = await self._get_json("/api/tags")
        models = data.get("models", []) if isinstance(data, dict) else []
        return [str(m["name"]) for m in models if isinstance(m, dict) and "name" in m]

    async def _get_json(self, path: str) -> Any:
        url = f"{self._base}{path}"
        try:
            response = await self._client.get(url, timeout=min(self._timeout_s, 15.0))
        except httpx.RequestError as exc:
            raise map_transport_error(exc, provider="Ollama", url=url) from exc
        if response.status_code >= 400:
            raise map_status(response.status_code, error_detail(response), provider="Ollama")
        try:
            return response.json()
        except ValueError as exc:
            raise ProviderUnavailable("Ollama returned a malformed response") from exc

    async def complete(self, request: CompletionRequest) -> RawCompletion:
        response, elapsed_ms = await self.chat_raw(request)

        if response.status_code >= 400:
            detail = error_detail(response)
            if response.status_code == 404 and "not found" in detail.lower():
                raise ProviderBadRequest(
                    f"Ollama: {clip(detail)} - download it with `ollama pull {request.model_id}`"
                )
            raise map_status(
                response.status_code,
                detail,
                provider="Ollama",
                retry_after_s=parse_retry_after(response.headers.get("Retry-After")),
            )

        try:
            data = response.json()
            text = data["message"]["content"]
            if not isinstance(text, str):
                raise TypeError("content is not a string")
        except (ValueError, KeyError, TypeError) as exc:
            raise ProviderUnavailable("Ollama returned a malformed response") from exc

        prompt_chars = sum(len(m.content) for m in request.messages)
        tokens_in = data.get("prompt_eval_count")
        tokens_out = data.get("eval_count")
        return RawCompletion(
            text=text,
            tokens_in=tokens_in if isinstance(tokens_in, int) else max(1, prompt_chars // 4),
            tokens_out=tokens_out if isinstance(tokens_out, int) else max(1, len(text) // 4),
            model_id=str(data.get("model") or request.model_id),
            latency_ms=elapsed_ms,
        )
