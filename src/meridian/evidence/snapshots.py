"""Snapshots: building them, storing them content-addressed, and verifying them on every read.

Invariants (blueprint 5.3, NFR-INT-01):
* ``text_sha256`` is the SHA-256 of the stored UTF-8 text; every read re-hashes and refuses
  corrupted content (``SnapshotCorrupt``), so a quote verified against a snapshot is verified
  against exactly the bytes whose hash the evidence row carries;
* storage is append-only and idempotent: the same (url, text) always yields the same
  ``snapshot_id`` and the first stored metadata is kept;
* blobs are content-addressed (identical text from different URLs is stored once);
* file names are built only from validated hex digests and UUIDs (no path traversal).

Two stores are provided behind one protocol: in memory (tests) and on the file system (default
object store). An S3-compatible store can implement the same protocol later.
"""

from __future__ import annotations

import json
import os
import re
import tempfile
from datetime import datetime
from pathlib import Path
from typing import Protocol
from uuid import NAMESPACE_URL, UUID, uuid5

from pydantic import ValidationError

from meridian.core.errors import MeridianError
from meridian.core.textutil import normalize_document_text, sha256_hex
from meridian.evidence.quotes import locate_quote
from meridian.schemas import ExtractionMethod, Snapshot

_HEX64 = re.compile(r"^[0-9a-f]{64}$")


class SnapshotError(MeridianError):
    """Base class for snapshot problems."""


class SnapshotNotFound(SnapshotError):
    """No snapshot with that id (or no blob for it)."""


class SnapshotCorrupt(SnapshotError):
    """Stored content does not match its recorded SHA-256 (tampering or disk damage)."""


def snapshot_id_for(url: str, text_sha256: str) -> UUID:
    """Deterministic id: re-fetching an unchanged page yields the same snapshot."""
    return uuid5(NAMESPACE_URL, f"meridian-snapshot\n{url}\n{text_sha256}")


def text_ref_for(text_sha256: str) -> str:
    return f"text/{text_sha256[:2]}/{text_sha256[2:4]}/{text_sha256}.txt"


def raw_ref_for(raw_sha256: str) -> str:
    return f"raw/{raw_sha256[:2]}/{raw_sha256[2:4]}/{raw_sha256}.bin"


def build_snapshot(
    *,
    url: str,
    final_url: str,
    retrieved_at: datetime,
    text: str,
    extraction_method: ExtractionMethod,
    extraction_quality: float,
    tool: str,
    http_status: int | None = None,
    content_type: str | None = None,
    raw: bytes | None = None,
    title: str | None = None,
    author: str | None = None,
    published_at: datetime | None = None,
    language: str | None = None,
    query: str | None = None,
) -> tuple[Snapshot, str]:
    """Create snapshot metadata and return it with the normalised text it describes."""
    normalised = normalize_document_text(text)
    if not normalised:
        raise SnapshotError("cannot snapshot empty text")
    text_sha = sha256_hex(normalised)
    raw_fields: dict[str, object] = {}
    if raw is not None:
        raw_sha = sha256_hex(raw)
        raw_fields = {"raw_sha256": raw_sha, "raw_ref": raw_ref_for(raw_sha), "raw_bytes": len(raw)}
    snapshot = Snapshot(
        snapshot_id=snapshot_id_for(url, text_sha),
        url=url,
        final_url=final_url,
        retrieved_at=retrieved_at,
        http_status=http_status,
        content_type=content_type,
        text_sha256=text_sha,
        text_chars=len(normalised),
        text_ref=text_ref_for(text_sha),
        title=title,
        author=author,
        published_at=published_at,
        language=language,
        extraction_method=extraction_method,
        extraction_quality=extraction_quality,
        tool=tool,
        query=query,
        **raw_fields,
    )
    return snapshot, normalised


class SnapshotStore(Protocol):
    def put(self, snapshot: Snapshot, text: str, raw: bytes | None = None) -> Snapshot:
        """Store (idempotent). Returns the stored metadata (the FIRST one if it already existed)."""
        ...

    def get(self, snapshot_id: UUID) -> Snapshot: ...

    def get_text(self, snapshot_id: UUID) -> str:
        """The stored text, re-hashed against ``text_sha256``; raises ``SnapshotCorrupt``."""
        ...

    def get_raw(self, snapshot_id: UUID) -> bytes | None: ...


def _check_put(snapshot: Snapshot, text: str, raw: bytes | None) -> None:
    if sha256_hex(text) != snapshot.text_sha256 or len(text) != snapshot.text_chars:
        raise SnapshotError("text does not match the snapshot's text_sha256 / text_chars")
    if normalize_document_text(text) != text:
        raise SnapshotError("text must be in normalised form (normalize_document_text)")
    if snapshot.snapshot_id != snapshot_id_for(snapshot.url, snapshot.text_sha256):
        raise SnapshotError("snapshot_id is not the deterministic id of (url, text_sha256)")
    if snapshot.text_ref != text_ref_for(snapshot.text_sha256):
        raise SnapshotError("text_ref does not match text_sha256")
    if (raw is None) != (snapshot.raw_sha256 is None):
        raise SnapshotError("raw bytes and raw_sha256 must be given together")
    if raw is not None and (
        sha256_hex(raw) != snapshot.raw_sha256 or len(raw) != snapshot.raw_bytes
    ):
        raise SnapshotError("raw bytes do not match raw_sha256 / raw_bytes")


class InMemorySnapshotStore:
    def __init__(self) -> None:
        self._meta: dict[UUID, Snapshot] = {}
        self._text: dict[str, str] = {}
        self._raw: dict[str, bytes] = {}

    def put(self, snapshot: Snapshot, text: str, raw: bytes | None = None) -> Snapshot:
        _check_put(snapshot, text, raw)
        existing = self._meta.get(snapshot.snapshot_id)
        if existing is not None:
            return existing
        self._text[snapshot.text_sha256] = text
        if raw is not None and snapshot.raw_sha256 is not None:
            self._raw[snapshot.raw_sha256] = raw
        self._meta[snapshot.snapshot_id] = snapshot
        return snapshot

    def get(self, snapshot_id: UUID) -> Snapshot:
        try:
            return self._meta[snapshot_id]
        except KeyError:
            raise SnapshotNotFound(f"no snapshot {snapshot_id}") from None

    def get_text(self, snapshot_id: UUID) -> str:
        snapshot = self.get(snapshot_id)
        text = self._text.get(snapshot.text_sha256)
        if text is None:
            raise SnapshotNotFound(f"text blob of snapshot {snapshot_id} is missing")
        if sha256_hex(text) != snapshot.text_sha256:
            raise SnapshotCorrupt(f"snapshot {snapshot_id}: stored text does not match its hash")
        return text

    def get_raw(self, snapshot_id: UUID) -> bytes | None:
        snapshot = self.get(snapshot_id)
        if snapshot.raw_sha256 is None:
            return None
        raw = self._raw.get(snapshot.raw_sha256)
        if raw is None:
            raise SnapshotNotFound(f"raw blob of snapshot {snapshot_id} is missing")
        if sha256_hex(raw) != snapshot.raw_sha256:
            raise SnapshotCorrupt(
                f"snapshot {snapshot_id}: stored raw bytes do not match their hash"
            )
        return raw


class FileSnapshotStore:
    """File-system object store: ``text/ab/cd/<sha>.txt``, ``raw/...``, ``meta/<uuid>.json``."""

    def __init__(self, root: str | Path) -> None:
        self.root = Path(root)
        self.root.mkdir(parents=True, exist_ok=True)

    # -- paths are built only from validated digests and UUIDs
    def _blob_path(self, ref: str, sha: str) -> Path:
        if not _HEX64.match(sha):
            raise SnapshotError("invalid digest")
        return self.root / ref

    def _meta_path(self, snapshot_id: UUID) -> Path:
        return self.root / "meta" / f"{snapshot_id}.json"

    @staticmethod
    def _write_atomic(path: Path, data: bytes) -> None:
        path.parent.mkdir(parents=True, exist_ok=True)
        handle, temp_name = tempfile.mkstemp(dir=path.parent, prefix=".tmp-")
        try:
            with os.fdopen(handle, "wb") as temp:
                temp.write(data)
            os.replace(temp_name, path)
        except BaseException:
            Path(temp_name).unlink(missing_ok=True)
            raise

    def put(self, snapshot: Snapshot, text: str, raw: bytes | None = None) -> Snapshot:
        _check_put(snapshot, text, raw)
        meta_path = self._meta_path(snapshot.snapshot_id)
        if meta_path.exists():
            return self.get(snapshot.snapshot_id)
        text_path = self._blob_path(snapshot.text_ref, snapshot.text_sha256)
        if not text_path.exists():
            self._write_atomic(text_path, text.encode("utf-8"))
        if raw is not None and snapshot.raw_ref and snapshot.raw_sha256:
            raw_path = self._blob_path(snapshot.raw_ref, snapshot.raw_sha256)
            if not raw_path.exists():
                self._write_atomic(raw_path, raw)
        payload = snapshot.model_dump_json(indent=2).encode("utf-8")
        self._write_atomic(meta_path, payload)  # written last: a snapshot exists only when complete
        return snapshot

    def get(self, snapshot_id: UUID) -> Snapshot:
        path = self._meta_path(snapshot_id)
        try:
            data = path.read_bytes()
        except FileNotFoundError:
            raise SnapshotNotFound(f"no snapshot {snapshot_id}") from None
        try:
            return Snapshot.model_validate_json(data)
        except (ValidationError, ValueError) as exc:
            raise SnapshotCorrupt(f"snapshot {snapshot_id}: unreadable metadata") from exc

    def get_text(self, snapshot_id: UUID) -> str:
        snapshot = self.get(snapshot_id)
        path = self._blob_path(snapshot.text_ref, snapshot.text_sha256)
        try:
            data = path.read_bytes()
        except FileNotFoundError:
            raise SnapshotNotFound(f"text blob of snapshot {snapshot_id} is missing") from None
        if sha256_hex(data) != snapshot.text_sha256:
            raise SnapshotCorrupt(f"snapshot {snapshot_id}: stored text does not match its hash")
        try:
            return data.decode("utf-8")
        except UnicodeDecodeError as exc:  # pragma: no cover - hash match implies valid text
            raise SnapshotCorrupt(f"snapshot {snapshot_id}: stored text is not UTF-8") from exc

    def get_raw(self, snapshot_id: UUID) -> bytes | None:
        snapshot = self.get(snapshot_id)
        if snapshot.raw_sha256 is None or snapshot.raw_ref is None:
            return None
        path = self._blob_path(snapshot.raw_ref, snapshot.raw_sha256)
        try:
            data = path.read_bytes()
        except FileNotFoundError:
            raise SnapshotNotFound(f"raw blob of snapshot {snapshot_id} is missing") from None
        if sha256_hex(data) != snapshot.raw_sha256:
            raise SnapshotCorrupt(
                f"snapshot {snapshot_id}: stored raw bytes do not match their hash"
            )
        return data

    def all_ids(self) -> list[UUID]:
        meta = self.root / "meta"
        if not meta.exists():
            return []
        return sorted(
            UUID(p.stem) for p in meta.glob("*.json") if re.fullmatch(r"[0-9a-f-]{36}", p.stem)
        )


def locate_in_snapshot(
    store: SnapshotStore, snapshot_id: UUID, excerpt: str
) -> tuple[int, int] | None:
    """Where ``excerpt`` occurs in the integrity-checked stored text, or None.

    Matching tolerates the same typographic and whitespace variants as ``locate_quote``; the
    returned offsets index the STORED text, which is what evidence rows must record.
    """
    return locate_quote(store.get_text(snapshot_id), excerpt)


def dump_snapshot_json(snapshot: Snapshot) -> str:
    return json.dumps(snapshot.model_dump(mode="json"), indent=2, sort_keys=True)
