"""Search configuration (``config/tools.yaml``, section ``search``)."""

from __future__ import annotations

from pathlib import Path
from typing import Literal
from urllib.parse import urlsplit

import yaml
from pydantic import Field, ValidationError, field_validator

from meridian.core.errors import ConfigError
from meridian.schemas import MeridianModel
from meridian.tools.search.process import ResultPolicy, UnknownDatePolicy


class SearchConfig(MeridianModel):
    provider: Literal["searxng", "tavily", "fixture"] = "searxng"

    # SearXNG. The operator chooses this endpoint (typically a local instance such as
    # http://localhost:8080); it is NOT a result URL, so private addresses are allowed here.
    base_url: str = "http://localhost:8080"
    categories: tuple[str, ...] = ("general",)
    engines: tuple[str, ...] = ()
    user_agent: str = (
        "MeridianBot/0.1 (+https://github.com/AdityaDabgotra/Multi_Agent_News_Generator)"
    )

    # Tavily (hosted API; the key is read from an environment variable, never from this file).
    tavily_base_url: str = "https://api.tavily.com"
    tavily_api_key_env: str = Field(default="TAVILY_API_KEY", pattern=r"^[A-Z][A-Z0-9_]*$")
    tavily_depth: Literal["basic", "advanced"] = "basic"  # advanced costs 2 credits per search
    tavily_topic: Literal["general", "news"] = "general"
    tavily_max_results: int = Field(default=20, ge=1, le=20)  # one credit, however many results

    # Fixtures: JSON Lines file of recorded responses (see ``RecordingProvider``).
    fixture_path: str | None = None

    timeout_s: float = Field(default=15.0, gt=0)
    max_response_bytes: int = Field(default=2 * 1024 * 1024, ge=1024)
    min_interval_s: float = Field(default=1.0, ge=0)  # between calls to the provider

    # Result policy (applied to every provider's output).
    blocked_domains: tuple[str, ...] = ()
    exclude_fact_check: bool = False
    max_per_domain: int | None = Field(default=None, ge=1)
    unknown_date_policy: UnknownDatePolicy = "keep"

    @field_validator("base_url")
    @classmethod
    def _plain_http_base_url(cls, value: str) -> str:
        parts = urlsplit(value.strip())
        if parts.scheme not in ("http", "https") or not parts.hostname:
            raise ValueError("base_url must be an http(s) URL with a host")
        if parts.username or parts.password or parts.query or parts.fragment:
            raise ValueError("base_url must not contain credentials, a query or a fragment")
        return value.strip().rstrip("/")

    @field_validator("tavily_base_url")
    @classmethod
    def _https_tavily_url(cls, value: str) -> str:
        parts = urlsplit(value.strip())
        if parts.scheme != "https" or not parts.hostname:
            raise ValueError("tavily_base_url must be an https URL with a host")
        if parts.username or parts.password or parts.query or parts.fragment:
            raise ValueError("tavily_base_url must not contain credentials, a query or a fragment")
        return value.strip().rstrip("/")

    @field_validator("user_agent")
    @classmethod
    def _plain_user_agent(cls, value: str) -> str:
        if not value.strip() or any(ord(c) < 32 or ord(c) > 126 for c in value):
            raise ValueError("user_agent must be non-empty printable ASCII")
        return value

    def result_policy(self, query_date_to: object = None) -> ResultPolicy:
        from datetime import date

        return ResultPolicy(
            blocked_domains=self.blocked_domains,
            exclude_fact_check=self.exclude_fact_check,
            max_per_domain=self.max_per_domain,
            unknown_date_policy=self.unknown_date_policy,
            date_to=query_date_to if isinstance(query_date_to, date) else None,
        )


def load_search_config(path: str | Path) -> SearchConfig:
    """Load the ``search`` section of a tools config file; unknown keys are errors."""
    file = Path(path)
    try:
        data = yaml.safe_load(file.read_text(encoding="utf-8")) or {}
    except (OSError, yaml.YAMLError) as exc:
        raise ConfigError(f"cannot read {file}: {exc}") from exc
    if not isinstance(data, dict) or not isinstance(data.get("search", {}), dict):
        raise ConfigError(f"{file}: expected a mapping with an optional 'search' mapping")
    try:
        return SearchConfig.model_validate(data.get("search", {}))
    except ValidationError as exc:
        raise ConfigError(f"{file}: invalid search configuration: {exc}") from exc
