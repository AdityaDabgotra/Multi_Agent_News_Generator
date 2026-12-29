"""Exercise the real profile against a simulated OpenAI endpoint. No credentials needed."""

import asyncio
import json
from pathlib import Path
from typing import Any

import httpx
import pytest

from meridian.cli.check_models import SCHEMAS
from meridian.core import ConfigError
from meridian.models import CompletionRequest, Message, build_router, load_models_config
from meridian.orchestration.quick_draft import RawQuickExpand

PROFILE = Path(__file__).resolve().parents[3] / "config" / "models.openai.yaml"


def _assert_closed(node: dict[str, Any]) -> None:
    assert "default" not in node
    if node.get("type") == "object":
        assert node["additionalProperties"] is False
        assert node["required"] == list(node["properties"])
    for key in ("properties", "$defs"):
        for child in node.get(key, {}).values():
            _assert_closed(child)
    for child in node.get("anyOf", []):
        _assert_closed(child)
    if "items" in node:
        _assert_closed(node["items"])


def test_openai_profile_requires_key_and_covers_all_agents() -> None:
    config = load_models_config(PROFILE)
    assert set(config.roles) == set(SCHEMAS)
    with pytest.raises(ConfigError, match="OPENAI_API_KEY"):
        build_router(config, environ={})
    for role, chain in config.roles.items():
        assert len(chain) == 1
        model = chain[0]
        assert model.family == model.provider == "openai"
        writing = role in {"write_news", "quick_draft", "pitch_news"}
        assert model.model == ("gpt-6.1-terra" if writing else "gpt-6-luna")


def test_openai_payloads_for_each_output_schema() -> None:
    config = load_models_config(PROFILE)

    def respond(request: httpx.Request) -> httpx.Response:
        assert str(request.url) == "https://api.openai.com/v1/chat/completions"
        assert request.headers["authorization"] == "Bearer synthetic-key"
        body = json.loads(request.content)
        assert body["max_completion_tokens"] == 1200
        assert "max_tokens" not in body and "temperature" not in body
        assert body["reasoning_effort"] == "none"
        output = body["response_format"]["json_schema"]
        assert output["strict"] is True
        _assert_closed(output["schema"])
        return httpx.Response(200, json={"choices": [{"message": {"content": "{}"}}]})

    async def run() -> None:
        bundle = build_router(
            config,
            environ={"OPENAI_API_KEY": "synthetic-key"},
            transport=httpx.MockTransport(respond),
        )
        try:
            for role, schema in [*SCHEMAS.items(), ("quick_draft", RawQuickExpand)]:
                req = CompletionRequest(
                    messages=(Message("user", "Output JSON"),),
                    model_id=config.roles[role][0].model,
                    max_tokens=1200,
                    json_schema=schema.model_json_schema(),
                )
                await bundle.adapters["openai"].complete(req)
                assert req.json_schema == schema.model_json_schema()
        finally:
            await bundle.aclose()

    asyncio.run(run())
