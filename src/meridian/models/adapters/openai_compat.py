"""Adapter for OpenAI-compatible chat APIs (``POST {base_url}/chat/completions``).

Works with hosted providers and with local servers that mimic the API (LM Studio, llama.cpp
server, vLLM). The API key is read by the caller (from an environment variable) and is only ever
placed in the Authorization header: it is never logged and never included in error messages.
"""

from __future__ import annotations

import asyncio
import time
from collections.abc import Awaitable, Callable
from typing import Any, Literal

import httpx

from meridian.models.adapters.http_errors import (
    error_detail,
    map_status,
    map_transport_error,
    parse_retry_after,
)
from meridian.models.errors import ProviderBadRequest, ProviderUnavailable
from meridian.models.types import CompletionRequest, RawCompletion

JsonMode = Literal["json_schema", "json_object", "off"]
MaxTokensParam = Literal["max_tokens", "max_completion_tokens"]


# Schema keywords that only bound a size or shape. Some hosted APIs reject a schema that has them
# ("too many states"). The reply is validated against the full schema here either way.
_LIMITS = ("maxItems", "minItems", "maxLength", "minLength", "pattern", "format")
_NAMED = ("properties", "$defs", "definitions")  # their keys are names, not keywords


def without_limits(schema: Any) -> Any:
    """A copy of a JSON schema without size and shape bounds."""
    if isinstance(schema, list):
        return [without_limits(item) for item in schema]
    if not isinstance(schema, dict):
        return schema
    result: dict[str, Any] = {}
    for key, value in schema.items():
        if key in _NAMED and isinstance(value, dict):
            result[key] = {name: without_limits(child) for name, child in value.items()}
        elif key not in _LIMITS:
            result[key] = without_limits(value)
    return result


def strict_output_schema(schema: Any) -> Any:
    """Copy a Pydantic response schema into OpenAI's closed-object schema subset."""
    if isinstance(schema, list):
        return [strict_output_schema(item) for item in schema]
    if not isinstance(schema, dict):
        return schema
    result: dict[str, Any] = {}
    for key, value in schema.items():
        if key in _NAMED and isinstance(value, dict):
            result[key] = {name: strict_output_schema(child) for name, child in value.items()}
        elif key != "default":
            result[key] = strict_output_schema(value)
    if result.get("type") == "object":
        if result.get("additionalProperties"):
            raise ProviderBadRequest("Strict output requires named object properties.")
        result["additionalProperties"] = False
        result["required"] = list(result.get("properties", {}))
    return result


class OpenAICompatibleAdapter:
    def __init__(
        self,
        base_url: str,
        *,
        api_key: str | None = None,
        json_mode: JsonMode = "json_schema",
        max_tokens_param: MaxTokensParam = "max_tokens",
        send_temperature: bool = True,
        timeout_s: float = 60.0,
        transport: httpx.AsyncBaseTransport | None = None,
        requests_per_minute: float | None = None,
        reasoning_effort: str | None = None,
        thinking_headroom: int = 0,
        drop_schema_limits: bool = False,
        strict_schema: bool = False,
        sleep: Callable[[float], Awaitable[None]] = asyncio.sleep,
        monotonic: Callable[[], float] = time.monotonic,
    ) -> None:
        self._base = base_url.rstrip("/")
        self._api_key = api_key
        self._json_mode = json_mode
        self._max_tokens_param = max_tokens_param
        self._send_temperature = send_temperature
        self._timeout_s = timeout_s
        self._client = httpx.AsyncClient(
            transport=transport, trust_env=False, follow_redirects=False
        )
        self._interval_s = 60.0 / requests_per_minute if requests_per_minute else 0.0
        self._reasoning_effort = reasoning_effort
        self._thinking_headroom = thinking_headroom
        self._drop_schema_limits = drop_schema_limits
        self._strict_schema = strict_schema
        self._sleep = sleep
        self._monotonic = monotonic
        self._next_start = 0.0
        self._pacing = asyncio.Lock()

    def __repr__(self) -> str:  # never reveal the key
        return f"OpenAICompatibleAdapter(base_url={self._base!r}, api_key=<hidden>)"

    async def aclose(self) -> None:
        await self._client.aclose()

    def _payload(self, request: CompletionRequest) -> dict[str, Any]:
        payload: dict[str, Any] = {
            "model": request.model_id,
            "messages": [{"role": m.role, "content": m.content} for m in request.messages],
            self._max_tokens_param: request.max_tokens + self._thinking_headroom,
            "stream": False,
        }
        if self._reasoning_effort is not None:
            payload["reasoning_effort"] = self._reasoning_effort
        if self._send_temperature:  # some hosted "reasoning" models accept only the default
            payload["temperature"] = request.temperature
        if self._json_mode == "json_schema" and request.json_schema is not None:
            schema: Any = request.json_schema
            if self._drop_schema_limits:
                schema = without_limits(schema)
            output = {"name": "output", "schema": schema}
            if self._strict_schema:
                output.update(strict=True, schema=strict_output_schema(schema))
            payload["response_format"] = {"type": "json_schema", "json_schema": output}
        elif self._json_mode == "json_object":
            payload["response_format"] = {"type": "json_object"}
        return payload

    async def _wait_for_turn(self) -> None:
        """Space requests out so a free plan's per-minute limit is not hit."""
        if not self._interval_s:
            return
        async with self._pacing:
            wait = self._next_start - self._monotonic()
            if wait > 0:
                await self._sleep(wait)
            self._next_start = self._monotonic() + self._interval_s

    async def complete(self, request: CompletionRequest) -> RawCompletion:
        url = f"{self._base}/chat/completions"
        headers = {"Authorization": f"Bearer {self._api_key}"} if self._api_key else {}
        timeout = request.timeout_s if request.timeout_s is not None else self._timeout_s
        await self._wait_for_turn()
        started = time.perf_counter()
        try:
            response = await self._client.post(
                url, json=self._payload(request), headers=headers, timeout=timeout
            )
        except httpx.RequestError as exc:
            raise map_transport_error(exc, provider="the model API", url=url) from exc
        elapsed_ms = int((time.perf_counter() - started) * 1000)

        if response.status_code >= 400:
            detail = error_detail(response)
            if self._api_key:  # some providers echo (part of) a rejected key in the error text
                detail = detail.replace(self._api_key, "<hidden>")
            raise map_status(
                response.status_code,
                detail,
                provider="the model API",
                retry_after_s=parse_retry_after(response.headers.get("Retry-After")),
            )

        try:
            data = response.json()
            message = data["choices"][0]["message"]
            if isinstance(message, dict) and message.get("refusal"):
                raise ProviderBadRequest("The model declined the request.")
            text = message["content"]
            if not isinstance(text, str):
                raise TypeError("content is not a string")
        except (ValueError, KeyError, IndexError, TypeError) as exc:
            raise ProviderUnavailable("the model API returned a malformed response") from exc

        usage = data.get("usage") if isinstance(data.get("usage"), dict) else {}
        prompt_chars = sum(len(m.content) for m in request.messages)
        tokens_in = usage.get("prompt_tokens")
        tokens_out = usage.get("completion_tokens")
        return RawCompletion(
            text=text,
            tokens_in=tokens_in if isinstance(tokens_in, int) else max(1, prompt_chars // 4),
            tokens_out=tokens_out if isinstance(tokens_out, int) else max(1, len(text) // 4),
            model_id=str(data.get("model") or request.model_id),
            latency_ms=elapsed_ms,
        )
