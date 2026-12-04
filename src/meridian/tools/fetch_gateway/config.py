"""Fetch gateway configuration (``config/tools.yaml``, section ``fetch``)."""

from __future__ import annotations

from pathlib import Path

import yaml
from pydantic import Field, ValidationError, field_validator

from meridian.core.errors import ConfigError
from meridian.schemas import MeridianModel

DEFAULT_CONTENT_TYPES: tuple[str, ...] = (
    "text/html",
    "application/xhtml+xml",
    "text/plain",
    "text/xml",
    "application/xml",
    "application/rss+xml",
    "application/atom+xml",
    "application/json",
    "application/feed+json",
    "application/pdf",
)


class FetchConfig(MeridianModel):
    # Identification. Replace the contact URL before crawling real sites (blueprint 9.3).
    user_agent: str = (
        "MeridianBot/0.1 (+https://github.com/AdityaDabgotra/Multi_Agent_News_Generator)"
    )
    robots_token: str = "MeridianBot"
    respect_robots: bool = True

    max_bytes: int = Field(default=5 * 1024 * 1024, ge=1024)  # decoded body cap (blueprint: 5 MB)
    robots_max_bytes: int = Field(default=512 * 1024, ge=1024)  # RFC 9309: parse at least 500 KiB
    max_redirects: int = Field(default=5, ge=0, le=10)
    block_https_downgrade: bool = True
    allowed_content_types: tuple[str, ...] = DEFAULT_CONTENT_TYPES
    allowed_ports: tuple[int, ...] = (80, 443)
    allowed_schemes: tuple[str, ...] = ("https", "http")
    allowed_domains: tuple[str, ...] | None = None
    extra_denied_networks: tuple[str, ...] = ()
    max_connect_attempts: int = Field(default=3, ge=1, le=5)

    connect_timeout_s: float = Field(default=5.0, gt=0)
    read_timeout_s: float = Field(default=15.0, gt=0)
    total_timeout_s: float = Field(default=30.0, gt=0)

    default_min_interval_s: float = Field(default=1.0, ge=0)  # per host, between requests
    max_crawl_delay_s: float = Field(default=30.0, ge=0)  # a robots Crawl-delay above this blocks
    robots_ttl_s: float = Field(default=24 * 3600.0, gt=0)
    robots_error_ttl_s: float = Field(default=600.0, gt=0)

    @field_validator("allowed_content_types")
    @classmethod
    def _lowercase_types(cls, value: tuple[str, ...]) -> tuple[str, ...]:
        if not value:
            raise ValueError("allowed_content_types must not be empty")
        return tuple(v.strip().lower() for v in value)

    @field_validator("user_agent")
    @classmethod
    def _plain_user_agent(cls, value: str) -> str:
        if not value.strip() or any(ord(c) < 32 or ord(c) > 126 for c in value):
            raise ValueError("user_agent must be non-empty printable ASCII")
        return value


def load_fetch_config(path: str | Path) -> FetchConfig:
    """Load the ``fetch`` section of a tools config file; unknown keys are errors."""
    file = Path(path)
    try:
        data = yaml.safe_load(file.read_text(encoding="utf-8")) or {}
    except (OSError, yaml.YAMLError) as exc:
        raise ConfigError(f"cannot read {file}: {exc}") from exc
    if not isinstance(data, dict) or not isinstance(data.get("fetch", {}), dict):
        raise ConfigError(f"{file}: expected a mapping with an optional 'fetch' mapping")
    try:
        return FetchConfig.model_validate(data.get("fetch", {}))
    except ValidationError as exc:
        raise ConfigError(f"{file}: invalid fetch configuration: {exc}") from exc
