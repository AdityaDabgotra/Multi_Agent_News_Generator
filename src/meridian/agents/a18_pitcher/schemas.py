"""Schemas and publisher catalog loader for A18 Publisher Pitch Agent."""

from __future__ import annotations

from pathlib import Path
from typing import Any, Literal
from urllib.parse import urlsplit

import yaml
from pydantic import BaseModel, ConfigDict, Field, ValidationError, field_validator

from meridian.core.errors import ConfigError
from meridian.schemas import GeneratedArticle, MeridianModel

# A plain address: no spaces, quotes, line breaks, "?" or "&", so it cannot add mail headers.
_EMAIL = r"^[A-Za-z0-9._%+-]{1,64}@[A-Za-z0-9-]+(\.[A-Za-z0-9-]+)+$"


class PublisherProfile(MeridianModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    publisher_id: str = Field(min_length=1, max_length=60, pattern=r"^[a-z0-9_-]+$")
    name: str = Field(min_length=1, max_length=120)
    desk: str = Field(min_length=1, max_length=120)
    beats: tuple[str, ...] = Field(default_factory=tuple, max_length=12)
    tone: str = Field(min_length=1, max_length=160)
    max_words: int = Field(default=180, ge=50, le=500)
    submission_email: str | None = Field(default=None, max_length=200, pattern=_EMAIL)
    portal_url: str | None = Field(default=None, max_length=400)
    webhook_url: str | None = Field(default=None, max_length=400)

    @field_validator("portal_url", "webhook_url")
    @classmethod
    def _web_address(cls, value: str | None) -> str | None:
        """Only plain http(s) links: never ``javascript:``, ``data:`` or a link with spaces."""
        if value is None:
            return None
        parts = urlsplit(value)
        if (
            parts.scheme not in ("http", "https")
            or not parts.netloc
            or any(c.isspace() or ord(c) < 32 for c in value)
        ):
            raise ValueError("must be a plain http:// or https:// address")
        return value


class PublishersCatalog(MeridianModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    version: str = "1.0"
    publishers: tuple[PublisherProfile, ...] = Field(min_length=1)


_DEFAULT_PUBLISHERS: tuple[PublisherProfile, ...] = (
    PublisherProfile(
        publisher_id="meridian_wire",
        name="Meridian General News Wire",
        desk="National & International News",
        beats=("economy", "policy", "general", "breaking"),
        tone="neutral wire-service AP style",
        max_words=180,
        submission_email="desk@meridian-wire.example",
        portal_url="https://meridian-wire.example/submit",
    ),
    PublisherProfile(
        publisher_id="tech_pulse",
        name="TechPulse Daily",
        desk="Technology & Innovation",
        beats=("ai", "technology", "science", "startups"),
        tone="crisp analytical tech journalism",
        max_words=160,
        submission_email="pitches@techpulse.example",
        portal_url="https://techpulse.example/editorial-pitch",
    ),
    PublisherProfile(
        publisher_id="policy_brief",
        name="Policy & Markets Review",
        desk="Economics & Public Policy",
        beats=("finance", "central banks", "regulation", "trade"),
        tone="formal data-driven policy brief",
        max_words=200,
        submission_email="editors@policybrief.example",
        portal_url="https://policybrief.example/contribute",
    ),
    PublisherProfile(
        publisher_id="civic_ledger",
        name="Civic Fact-Check Syndicate",
        desk="Public Interest & Accountability",
        beats=("fact-check", "governance", "health", "environment"),
        tone="transparent evidence-first reporting",
        max_words=180,
        submission_email="syndicate@civicledger.example",
        portal_url="https://civicledger.example/pitch",
    ),
)


def default_publishers() -> dict[str, PublisherProfile]:
    """In-code default publisher catalog (kept in sync with config/publishers.yaml)."""
    return {p.publisher_id: p for p in _DEFAULT_PUBLISHERS}


def load_publishers(path: str | Path) -> dict[str, PublisherProfile]:
    """Load and validate publishers YAML file. Raises ConfigError on any problem."""
    file = Path(path)
    try:
        raw: Any = yaml.safe_load(file.read_text(encoding="utf-8"))
    except FileNotFoundError as exc:
        raise ConfigError(f"publishers file not found: {file}") from exc
    except yaml.YAMLError as exc:
        raise ConfigError(f"publishers file is not valid YAML: {file}") from exc
    if not isinstance(raw, dict):
        raise ConfigError("publishers file must contain a mapping at the top level")
    try:
        catalog = PublishersCatalog.model_validate(raw)
    except ValidationError as exc:
        raise ConfigError(f"invalid publishers catalog: {exc}") from exc
    result: dict[str, PublisherProfile] = {}
    for pub in catalog.publishers:
        if pub.publisher_id in result:
            raise ConfigError(f"duplicate publisher_id: {pub.publisher_id!r}")
        result[pub.publisher_id] = pub
    return result


class RawPitch(BaseModel):
    """LLM-facing schema for pitch_news@1."""

    model_config = ConfigDict(extra="ignore")

    subject_line: str = ""
    hook: str = ""
    why_now: str = ""
    pitch_body: str = ""
    key_facts: list[str] = Field(default_factory=list)


class NewsPitch(MeridianModel):
    publisher_id: str
    publisher_name: str
    desk: str
    subject_line: str = Field(min_length=5, max_length=200)
    hook: str = Field(min_length=5, max_length=400)
    why_now: str = Field(min_length=5, max_length=400)
    pitch_body: str = Field(min_length=20, max_length=4000)
    key_facts: list[str] = Field(default_factory=list, max_length=8)
    word_count: int = Field(ge=1)
    submission_email: str | None = None
    portal_url: str | None = None
    mailto_link: str | None = None
    pitch_source: Literal["llm", "deterministic"] = "deterministic"


class PitchInput(MeridianModel):
    article: GeneratedArticle
    targets: list[PublisherProfile] = Field(min_length=1, max_length=10)
    editor_note: str = Field(default="", max_length=400)
    source_urls: list[str] = Field(default_factory=list)
    deterministic_only: bool = False


class PitchOutput(MeridianModel):
    pitches: list[NewsPitch] = Field(default_factory=list)
    warnings: list[str] = Field(default_factory=list)
