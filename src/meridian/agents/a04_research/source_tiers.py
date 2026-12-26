"""Editable source tier classification (official, established_news, exam_prep, unknown).

Never drops or filters any source — only assigns a display label so readers can distinguish
official bodies and established newsrooms from exam-preparation and unknown sites.
"""

from __future__ import annotations

from functools import lru_cache
from pathlib import Path
from typing import Any, Literal

import yaml
from pydantic import ConfigDict, Field, ValidationError

from meridian.agents.a04_research.selection import _is_official, _matches, domain_of
from meridian.core.errors import ConfigError
from meridian.schemas import MeridianModel

SourceTier = Literal["official", "established_news", "exam_prep", "unknown"]

DEFAULT_SOURCES_CONFIG = Path("config/sources.yaml")

TIER_LABELS: dict[SourceTier, str] = {
    "official": "Official",
    "established_news": "Established news",
    "exam_prep": "Exam prep",
    "unknown": "Unknown source",
}


class SourceTierConfig(MeridianModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    version: str = "1.0"
    official: tuple[str, ...] = Field(default_factory=tuple)
    established_news: tuple[str, ...] = Field(default_factory=tuple)
    exam_prep: tuple[str, ...] = Field(default_factory=tuple)


def _norm_domains(values: tuple[str, ...]) -> tuple[str, ...]:
    cleaned: list[str] = []
    for raw in values:
        item = raw.strip().lower().removeprefix("www.").rstrip(".")
        if item:
            cleaned.append(item)
    return tuple(dict.fromkeys(cleaned))


def load_source_tiers(path: str | Path) -> SourceTierConfig:
    """Load and validate an editable source tiers YAML file."""
    file = Path(path)
    try:
        raw: Any = yaml.safe_load(file.read_text(encoding="utf-8"))
    except FileNotFoundError as exc:
        raise ConfigError(f"sources config not found: {file}") from exc
    except yaml.YAMLError as exc:
        raise ConfigError(f"sources config is not valid YAML: {file}") from exc
    if not isinstance(raw, dict):
        raise ConfigError("sources config must contain a mapping at the top level")
    try:
        parsed = SourceTierConfig.model_validate(raw)
    except ValidationError as exc:
        raise ConfigError(f"invalid sources config: {exc}") from exc
    return SourceTierConfig(
        version=parsed.version,
        official=_norm_domains(parsed.official),
        established_news=_norm_domains(parsed.established_news),
        exam_prep=_norm_domains(parsed.exam_prep),
    )


@lru_cache(maxsize=1)
def default_source_tiers() -> SourceTierConfig:
    """Load ``config/sources.yaml`` if present, otherwise return empty lists (suffix rules apply)."""
    if DEFAULT_SOURCES_CONFIG.exists():
        return load_source_tiers(DEFAULT_SOURCES_CONFIG)
    return SourceTierConfig()


def classify_source_tier(
    domain_or_url: str,
    config: SourceTierConfig | None = None,
) -> SourceTier:
    """Classify a domain or URL into one of the four visible source tiers."""
    host = domain_of(domain_or_url) if "://" in domain_or_url else domain_or_url.lower().strip()
    for prefix in ("www.", "m.", "amp."):
        if host.startswith(prefix):
            host = host[len(prefix) :]
    host = host.rstrip(".")
    if not host:
        return "unknown"
    cfg = config if config is not None else default_source_tiers()
    if _is_official(host) or _matches(host, cfg.official):
        return "official"
    if _matches(host, cfg.established_news):
        return "established_news"
    if _matches(host, cfg.exam_prep):
        return "exam_prep"
    return "unknown"
