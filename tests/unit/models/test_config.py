import asyncio
import json
import random
from pathlib import Path
from typing import Any

import httpx
import pytest
from pydantic import BaseModel

from meridian.core import BudgetGovernor, BudgetLimits, ConfigError, FixedClock
from meridian.models import (
    Message,
    ModelsConfig,
    OllamaAdapter,
    OpenAICompatibleAdapter,
    RecordingAdapter,
    build_router,
    load_models_config,
)

REPO_ROOT = Path(__file__).resolve().parents[3]

VALID = """
providers:
  local: {kind: ollama, base_url: "http://localhost:11434", timeout_s: 120}
  hosted: {kind: openai_compatible, base_url: "https://api.example.test/v1", api_key_env: TEST_KEY}
roles:
  r:
    - {provider: local, model: "m-local", family: fam-a}
    - {provider: hosted, model: "m-hosted", family: fam-b}
router: {retry_base_delay_s: 0, retry_jitter_s: 0}
"""


class Answer(BaseModel):
    answer: str


def write(tmp_path: Path, text: str) -> Path:
    path = tmp_path / "models.yaml"
    path.write_text(text, encoding="utf-8")
    return path


def test_repo_default_config_is_valid_and_builds_without_secrets() -> None:
    config = load_models_config(REPO_ROOT / "config" / "models.yaml")
    assert "claim_extract" in config.roles
    bundle = build_router(config, environ={})
    assert isinstance(bundle.adapters["local"], OllamaAdapter)
    asyncio.run(bundle.aclose())


def test_loads_both_provider_kinds(tmp_path: Path) -> None:
    config = load_models_config(write(tmp_path, VALID))
    assert isinstance(config, ModelsConfig)
    assert config.providers["local"].kind == "ollama"
    assert config.providers["hosted"].kind == "openai_compatible"
    assert [e.family for e in config.roles["r"]] == ["fam-a", "fam-b"]


def test_missing_api_key_env_var_is_a_clear_error(tmp_path: Path) -> None:
    config = load_models_config(write(tmp_path, VALID))
    with pytest.raises(ConfigError, match="TEST_KEY"):
        build_router(config, environ={})


def test_unused_provider_does_not_require_its_key(tmp_path: Path) -> None:
    text = VALID.replace('    - {provider: hosted, model: "m-hosted", family: fam-b}\n', "")
    bundle = build_router(load_models_config(write(tmp_path, text)), environ={})
    assert list(bundle.adapters) == ["local"]
    asyncio.run(bundle.aclose())


def test_api_key_comes_from_the_environment(tmp_path: Path) -> None:
    config = load_models_config(write(tmp_path, VALID))
    bundle = build_router(config, environ={"TEST_KEY": "sk-abc"})
    adapter = bundle.adapters["hosted"]
    assert isinstance(adapter, OpenAICompatibleAdapter) and "sk-abc" not in repr(adapter)
    asyncio.run(bundle.aclose())


ROLE_A = "roles: {r: [{provider: a, model: m, family: f}]}"


@pytest.mark.parametrize(
    "bad",
    [
        "not: [valid",  # YAML syntax
        "- just\n- a list",
        "providers: {}\nroles: {r: []}",  # empty chain
        "providers: {a: {kind: ollama}}\nroles: {r: [{provider: zzz, model: m, family: f}]}",
        "providers: {a: {kind: carrier_pigeon}}\n" + ROLE_A,
        "providers: {a: {kind: ollama, surprise: 1}}\n" + ROLE_A,
        "providers: {a: {kind: ollama}}\nroles: {r: [{provider: a, model: m}]}",  # family missing
        "providers: {a: {kind: ollama, timeout_s: 0}}\n" + ROLE_A,
    ],
)
def test_invalid_configs_raise_config_error(tmp_path: Path, bad: str) -> None:
    with pytest.raises(ConfigError):
        load_models_config(write(tmp_path, bad))


def test_missing_file_raises_config_error(tmp_path: Path) -> None:
    with pytest.raises(ConfigError):
        load_models_config(tmp_path / "nope.yaml")


def ollama_reply(text: str) -> dict[str, Any]:
    return {
        "model": "m-local",
        "message": {"role": "assistant", "content": text},
        "prompt_eval_count": 3,
        "eval_count": 2,
    }


def test_end_to_end_config_to_router_to_validated_object(tmp_path: Path) -> None:
    """Config -> adapters -> router -> HTTP (simulated) -> validated Pydantic object."""
    bodies: list[dict[str, Any]] = []

    def handler(request: httpx.Request) -> httpx.Response:
        bodies.append(json.loads(request.content))
        return httpx.Response(200, json=ollama_reply('{"answer": "hello"}'))

    config = load_models_config(write(tmp_path, VALID))
    clock = FixedClock(
        __import__("datetime").datetime(2026, 11, 10, tzinfo=__import__("datetime").UTC)
    )
    bundle = build_router(
        config,
        environ={"TEST_KEY": "k"},
        clock=clock,
        transport=httpx.MockTransport(handler),
        rng=random.Random(0),
    )
    governor = BudgetGovernor(BudgetLimits(5, 100_000, 5, 2, 60), clock=clock)

    async def go() -> Any:
        try:
            return await bundle.router.complete("r", [Message("user", "hi")], Answer, governor)
        finally:
            await bundle.aclose()

    result = asyncio.run(go())
    assert result.value == Answer(answer="hello") and result.model.model_id == "m-local"
    assert (
        bodies[0]["format"]["properties"]["answer"]["type"] == "string"
    )  # schema reached the server


def test_failover_from_local_to_hosted_through_config(tmp_path: Path) -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        if "api.example.test" in str(request.url):
            return httpx.Response(
                200,
                json={
                    "choices": [{"message": {"content": '{"answer": "from hosted"}'}}],
                    "usage": {"prompt_tokens": 1, "completion_tokens": 1},
                },
            )
        return httpx.Response(500, json={"error": "local model crashed"})

    async def no_sleep(_: float) -> None:
        return None

    config = load_models_config(write(tmp_path, VALID))
    bundle = build_router(
        config, environ={"TEST_KEY": "k"}, transport=httpx.MockTransport(handler), sleep=no_sleep
    )
    governor = BudgetGovernor(BudgetLimits(20, 100_000, 5, 2, 600))

    async def go() -> Any:
        try:
            return await bundle.router.complete("r", [Message("user", "hi")], Answer, governor)
        finally:
            await bundle.aclose()

    result = asyncio.run(go())
    assert (
        result.value.answer == "from hosted"
        and result.failovers == 1
        and result.model.provider == "hosted"
    )


def test_wrap_hook_can_record_every_response(tmp_path: Path) -> None:
    record = tmp_path / "golden.jsonl"

    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, json=ollama_reply('{"answer": "x"}'))

    text = VALID.replace('    - {provider: hosted, model: "m-hosted", family: fam-b}\n', "")
    config = load_models_config(write(tmp_path, text))
    bundle = build_router(
        config,
        transport=httpx.MockTransport(handler),
        wrap=lambda name, adapter: RecordingAdapter(adapter, record),
    )
    governor = BudgetGovernor(BudgetLimits(5, 100_000, 5, 2, 60))

    async def go() -> None:
        try:
            await bundle.router.complete("r", [Message("user", "hi")], Answer, governor)
        finally:
            await bundle.aclose()

    asyncio.run(go())
    lines = record.read_text(encoding="utf-8").splitlines()
    assert len(lines) == 1 and json.loads(lines[0])["text"] == '{"answer": "x"}'


def test_default_config_disables_thinking_for_the_example_qwen3_model() -> None:
    """Regression for the first real-world failure: thinking models returned empty answers."""
    config = load_models_config(REPO_ROOT / "config" / "models.yaml")
    provider = config.providers["local"]
    assert provider.kind == "ollama" and provider.think is False  # type: ignore[union-attr]


# --- Step 5.5e: hosted provider options and key safety ------------------------------------------

OPENAI_STYLE = """
providers:
  local: {kind: ollama}
  openai:
    kind: openai_compatible
    base_url: "https://api.openai.com/v1"
    api_key_env: OPENAI_KEY_TEST
    max_tokens_param: max_completion_tokens
    send_temperature: false
roles:
  r:
    - {provider: openai, model: "some-model", family: openai}
    - {provider: local, model: "qwen3:4b", family: qwen}
"""


def test_hosted_options_are_read_and_reach_the_adapter(tmp_path: Path) -> None:
    config = load_models_config(write(tmp_path, OPENAI_STYLE))
    provider = config.providers["openai"]
    assert (
        provider.max_tokens_param == "max_completion_tokens" and provider.send_temperature is False
    )  # type: ignore[union-attr]
    bundle = build_router(config, environ={"OPENAI_KEY_TEST": "sk-secret"})
    adapter = bundle.adapters["openai"]
    assert adapter._max_tokens_param == "max_completion_tokens"  # type: ignore[attr-defined]
    assert adapter._send_temperature is False and "sk-secret" not in repr(adapter)  # type: ignore[attr-defined]


@pytest.mark.parametrize(
    "base_url",
    [
        "http://api.openai.com/v1",
        "ftp://x/v1",
        "https://user:pw@api.openai.com/v1",
        "api.openai.com/v1",
    ],
)
def test_a_provider_with_an_api_key_must_use_plain_https_without_credentials(
    tmp_path: Path, base_url: str
) -> None:
    text = OPENAI_STYLE.replace("https://api.openai.com/v1", base_url)
    with pytest.raises(ConfigError):
        load_models_config(write(tmp_path, text))


def test_a_local_http_endpoint_is_allowed_even_with_a_key(tmp_path: Path) -> None:
    text = OPENAI_STYLE.replace("https://api.openai.com/v1", "http://localhost:8000/v1")
    assert (
        load_models_config(write(tmp_path, text))
        .providers["openai"]
        .base_url.startswith("http://localhost")
    )


def test_an_unknown_token_parameter_name_is_refused(tmp_path: Path) -> None:
    with pytest.raises(ConfigError):
        load_models_config(
            write(tmp_path, OPENAI_STYLE.replace("max_completion_tokens", "max_new_tokens"))
        )
