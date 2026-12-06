"""Ingestion: turning fetched pages into stored, hashed snapshots (S03 and storage)."""

from meridian.ingestion.config import SnapshotsConfig, load_snapshots_config, open_store
from meridian.ingestion.snapshotting import (
    PageSnapshot,
    asnapshot_fetch_result,
    fetch_and_snapshot,
    snapshot_fetch_result,
)

__all__ = [
    "PageSnapshot",
    "SnapshotsConfig",
    "asnapshot_fetch_result",
    "fetch_and_snapshot",
    "load_snapshots_config",
    "open_store",
    "snapshot_fetch_result",
]
