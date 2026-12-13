"""Spacing out requests for providers with a per-minute limit."""

import asyncio
import json

import httpx

from meridian.models.adapters.openai_compat import OpenAICompatibleAdapter
from meridian.models.types import CompletionRequest, Message


def run(rpm: float | None, gaps: list[float]) -> tuple[list[float], list[float]]:
    """Make one call, then one after each gap; returns (send times, waits)."""
    now = [100.0]
    sent: list[float] = []
    waits: list[float] = []

    async def sleep(seconds: float) -> None:
        waits.append(seconds)
        now[0] += seconds

    def handle(request: httpx.Request) -> httpx.Response:
        sent.append(now[0])
        assert "reasoning_effort" not in json.loads(request.content)
        return httpx.Response(200, json={"choices": [{"message": {"content": "{}"}}]})

    async def go() -> None:
        adapter = OpenAICompatibleAdapter(
            "https://api.example/v1",
            transport=httpx.MockTransport(handle),
            requests_per_minute=rpm,
            sleep=sleep,
            monotonic=lambda: now[0],
        )
        request = CompletionRequest(messages=(Message("user", "x"),), model_id="m", max_tokens=10)
        await adapter.complete(request)
        for gap in gaps:
            now[0] += gap
            await adapter.complete(request)
        await adapter.aclose()

    asyncio.run(go())
    return sent, waits


def test_calls_are_kept_at_least_one_interval_apart() -> None:
    sent, waits = run(10, [0.0, 2.0, 30.0])
    assert waits == [6.0, 4.0] and sent == [100.0, 106.0, 112.0, 142.0]


def test_without_a_limit_nothing_waits() -> None:
    assert run(None, [0.0, 0.0])[1] == []
