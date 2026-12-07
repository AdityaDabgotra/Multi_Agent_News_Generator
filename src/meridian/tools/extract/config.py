"""Extraction configuration (``config/tools.yaml``, section ``extract``)."""

from __future__ import annotations

from pathlib import Path

import yaml
from pydantic import Field, ValidationError

from meridian.core.errors import ConfigError
from meridian.schemas import MeridianModel


class ExtractConfig(MeridianModel):
    max_chars: int = Field(default=500_000, ge=1_000)  # longer text is cut (with a warning)
    max_tree_size: int = Field(default=100_000, ge=1_000)  # HTML elements; larger pages are refused
    include_tables: bool = True  # tables carry statistics; they come out as pipe-separated rows
    favor_precision: bool = True  # prefer dropping boilerplate over keeping every paragraph
    good_words: int = Field(default=150, ge=1)  # word count at which quality reaches 1.0
    # trafilatura often drops the visible headline (an <h1> in a header outside the story block);
    # claims live in headlines, so it is restored to the top of the text when missing.
    include_headline: bool = True


def load_extract_config(path: str | Path) -> ExtractConfig:
    """Load the ``extract`` section of a tools config file; unknown keys are errors."""
    file = Path(path)
    try:
        data = yaml.safe_load(file.read_text(encoding="utf-8")) or {}
    except (OSError, yaml.YAMLError) as exc:
        raise ConfigError(f"cannot read {file}: {exc}") from exc
    if not isinstance(data, dict) or not isinstance(data.get("extract", {}), dict):
        raise ConfigError(f"{file}: expected a mapping with an optional 'extract' mapping")
    try:
        return ExtractConfig.model_validate(data.get("extract", {}))
    except ValidationError as exc:
        raise ConfigError(f"{file}: invalid extract configuration: {exc}") from exc
