"""Snapshot storage configuration (``config/tools.yaml``, section ``snapshots``)."""

from __future__ import annotations

from pathlib import Path

import yaml
from pydantic import ValidationError

from meridian.core.errors import ConfigError
from meridian.evidence import FileSnapshotStore
from meridian.schemas import MeridianModel


class SnapshotsConfig(MeridianModel):
    directory: str = "data/snapshots"  # file-system object store root
    # Raw HTML/PDF bytes are kept only when asked: the blueprint stores them per source licence
    # (`fetch_policy.snapshot`), and extracted text is what evidence is verified against.
    store_raw: bool = False


def load_snapshots_config(path: str | Path) -> SnapshotsConfig:
    """Load the ``snapshots`` section of a tools config file; unknown keys are errors."""
    file = Path(path)
    try:
        data = yaml.safe_load(file.read_text(encoding="utf-8")) or {}
    except (OSError, yaml.YAMLError) as exc:
        raise ConfigError(f"cannot read {file}: {exc}") from exc
    if not isinstance(data, dict) or not isinstance(data.get("snapshots", {}), dict):
        raise ConfigError(f"{file}: expected a mapping with an optional 'snapshots' mapping")
    try:
        return SnapshotsConfig.model_validate(data.get("snapshots", {}))
    except ValidationError as exc:
        raise ConfigError(f"{file}: invalid snapshots configuration: {exc}") from exc


def open_store(config: SnapshotsConfig) -> FileSnapshotStore:
    return FileSnapshotStore(config.directory)
