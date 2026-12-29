"""Model configuration: providers and per-role fallback chains, loaded from YAML.

Example (config/models.yaml)::

    providers:
      local:  {kind: ollama, base_url: "http://localhost:11434"}
      hosted: {kind: openai_compatible, base_url: "https://api.example.com/v1", api_key_env: MY_KEY}
    roles:
      claim_extract:
        - {provider: local,  model: "qwen3:4b", family: qwen}
        - {provider: hosted, model: "some-model", family: other}

API keys are never stored in the file: ``api_key_env`` names an environment variable. Only
providers that some role actually uses are built, so an unused hosted provider does not require
its key to be set.
"""

from __future__ import annotations

import os
import random
from collections.abc import Awaitable, Callable, Mapping
from dataclasses import dataclass
from pathlib import Path
from typing import Annotated, Any, Literal
from urllib.parse import urlsplit

import yaml
from pydantic import BaseModel, ConfigDict, Field, ValidationError, model_validator

from meridian.core.clock import Clock
from meridian.core.errors import ConfigError
from meridian.models.adapters.base import ModelAdapter
from meridian.models.adapters.ollama import OllamaAdapter
from meridian.models.adapters.openai_compat import OpenAICompatibleAdapter
from meridian.models.retry import RetryPolicy
from meridian.models.router import ModelRouter, Sleeper
from meridian.models.types import ModelRef, RoleRoute


class _Strict(BaseModel):
    model_config = ConfigDict(extra="forbid")


class OllamaProvider(_Strict):
    kind: Literal["ollama"]
    base_url: str = "http://localhost:11434"
    json_mode: Literal["schema", "json", "off"] = "schema"
    num_ctx: int | None = Field(default=8192, ge=256)
    think: bool | None = None
    keep_alive: str | None = None
    timeout_s: float = Field(default=300.0, gt=0)


class OpenAICompatProvider(_Strict):
    kind: Literal["openai_compatible"]
    base_url: str
    api_key_env: str | None = None
    json_mode: Literal["json_schema", "json_object", "off"] = "json_schema"
    # Newer hosted models can reject `max_tokens` (they want `max_completion_tokens`) and any
    # temperature other than their default: set these per provider; check the provider's docs.
    max_tokens_param: Literal["max_tokens", "max_completion_tokens"] = "max_tokens"
    send_temperature: bool = True
    timeout_s: float = Field(default=60.0, gt=0)
    # Free plans limit requests per minute: calls to this provider are spaced out to stay under it.
    requests_per_minute: float | None = Field(default=None, gt=0)
    # For models that think before answering ("minimal", "low", ...): thinking costs output tokens.
    reasoning_effort: str | None = Field(default=None, min_length=1)
    # Added to every answer budget, for models whose thinking counts against it.
    thinking_headroom: int = Field(default=0, ge=0, le=16000)
    # Send schemas without size limits, for APIs that reject them; replies are still validated.
    drop_schema_limits: bool = False
    strict_schema: bool = False

    @model_validator(mode="after")
    def _key_only_over_https(self) -> OpenAICompatProvider:
        """An API key must never travel over plain http (except to this machine)."""
        parts = urlsplit(self.base_url)
        local = parts.hostname in ("localhost", "127.0.0.1", "::1")
        if self.api_key_env and parts.scheme != "https" and not local:
            raise ValueError("a provider with api_key_env must use an https base_url")
        if parts.scheme not in ("http", "https") or not parts.hostname:
            raise ValueError("base_url must be an http(s) URL with a host")
        if parts.username or parts.password:
            raise ValueError("base_url must not contain credentials")
        return self


ProviderConfig = Annotated[OllamaProvider | OpenAICompatProvider, Field(discriminator="kind")]


class ModelEntry(_Strict):
    provider: str
    model: str = Field(min_length=1)
    family: str = Field(min_length=1)


class RouterSettings(_Strict):
    max_repairs: int = Field(default=2, ge=0)
    retry_max_attempts: int = Field(default=3, ge=1)
    retry_base_delay_s: float = Field(default=2.0, ge=0)
    retry_max_delay_s: float = Field(default=30.0, ge=0)
    retry_jitter_s: float = Field(default=1.0, ge=0)


class ModelsConfig(_Strict):
    providers: dict[str, ProviderConfig]
    roles: dict[str, list[ModelEntry]]
    router: RouterSettings = RouterSettings()

    @model_validator(mode="after")
    def _check_references(self) -> ModelsConfig:
        for role, entries in self.roles.items():
            if not entries:
                raise ValueError(f"role '{role}' has an empty model list")
            for entry in entries:
                if entry.provider not in self.providers:
                    raise ValueError(f"role '{role}' uses unknown provider '{entry.provider}'")
        return self


def load_models_config(path: str | Path) -> ModelsConfig:
    file = Path(path)
    try:
        raw: Any = yaml.safe_load(file.read_text(encoding="utf-8"))
    except FileNotFoundError as exc:
        raise ConfigError(f"model config not found: {file}") from exc
    except yaml.YAMLError as exc:
        raise ConfigError(f"model config is not valid YAML: {file}") from exc
    if not isinstance(raw, dict):
        raise ConfigError("model config must contain a mapping at the top level")
    try:
        return ModelsConfig.model_validate(raw)
    except ValidationError as exc:
        raise ConfigError(f"invalid model config: {exc}") from exc


@dataclass
class RouterBundle:
    """A built router plus a coroutine that closes the HTTP clients behind it."""

    router: ModelRouter
    adapters: dict[str, ModelAdapter]
    _closers: list[Callable[[], Awaitable[None]]]

    async def aclose(self) -> None:
        for close in self._closers:
            await close()


def build_router(
    config: ModelsConfig,
    *,
    environ: Mapping[str, str] | None = None,
    clock: Clock | None = None,
    transport: Any | None = None,
    wrap: Callable[[str, ModelAdapter], ModelAdapter] | None = None,
    sleep: Sleeper | None = None,
    rng: random.Random | None = None,
) -> RouterBundle:
    """Create adapters for the providers in use and assemble the router.

    ``transport`` (an ``httpx.AsyncBaseTransport``) is passed to every adapter; tests use it to
    simulate servers. ``wrap`` can decorate each adapter (e.g. with a RecordingAdapter).
    """
    env = os.environ if environ is None else environ
    used = {entry.provider for entries in config.roles.values() for entry in entries}
    adapters: dict[str, ModelAdapter] = {}
    closers: list[Callable[[], Awaitable[None]]] = []
    for name in sorted(used):
        provider = config.providers[name]
        built: OllamaAdapter | OpenAICompatibleAdapter
        if isinstance(provider, OllamaProvider):
            built = OllamaAdapter(
                provider.base_url,
                json_mode=provider.json_mode,
                num_ctx=provider.num_ctx,
                think=provider.think,
                keep_alive=provider.keep_alive,
                timeout_s=provider.timeout_s,
                transport=transport,
            )
        else:
            api_key = None
            if provider.api_key_env:
                api_key = env.get(provider.api_key_env)
                if not api_key:
                    raise ConfigError(
                        f"environment variable {provider.api_key_env} is not set "
                        f"(needed by provider '{name}')"
                    )
            built = OpenAICompatibleAdapter(
                provider.base_url,
                api_key=api_key,
                json_mode=provider.json_mode,
                max_tokens_param=provider.max_tokens_param,
                send_temperature=provider.send_temperature,
                timeout_s=provider.timeout_s,
                transport=transport,
                requests_per_minute=provider.requests_per_minute,
                reasoning_effort=provider.reasoning_effort,
                thinking_headroom=provider.thinking_headroom,
                drop_schema_limits=provider.drop_schema_limits,
                strict_schema=provider.strict_schema,
            )
        closers.append(built.aclose)
        adapters[name] = wrap(name, built) if wrap else built

    routes = {
        role: RoleRoute(role, tuple(ModelRef(e.provider, e.model, e.family) for e in entries))
        for role, entries in config.roles.items()
    }
    settings = config.router
    router = ModelRouter(
        adapters,
        routes,
        clock=clock,
        retry=RetryPolicy(
            max_attempts=settings.retry_max_attempts,
            base_delay_s=settings.retry_base_delay_s,
            max_delay_s=settings.retry_max_delay_s,
            jitter_s=settings.retry_jitter_s,
        ),
        max_repairs=settings.max_repairs,
        sleep=sleep,
        rng=rng,
    )
    return RouterBundle(router, adapters, closers)
