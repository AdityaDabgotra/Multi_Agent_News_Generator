"""Snapshots: building, content-addressed storage, integrity on every read, quote location."""

from __future__ import annotations

from collections.abc import Callable
from datetime import UTC, datetime
from pathlib import Path
from uuid import UUID, uuid4

import pytest
from hypothesis import HealthCheck, given, settings
from hypothesis import strategies as st

from meridian.core.textutil import normalize_document_text, sha256_hex
from meridian.evidence import (
    FileSnapshotStore,
    InMemorySnapshotStore,
    SnapshotCorrupt,
    SnapshotError,
    SnapshotNotFound,
    SnapshotStore,
    build_snapshot,
    locate_in_snapshot,
    snapshot_id_for,
    verify_quote,
)

NOW = datetime(2026, 12, 5, 12, 0, tzinfo=UTC)
ARTICLE = (
    "The Northern Reserve Bank raised its benchmark interest rate by 25 basis points.\n\n"
    "The bank\u2019s governor told reporters, \u201cWe acted decisively.\u201d"
)


def make(
    text: str = ARTICLE, url: str = "https://a.example/x", raw: bytes | None = None, **kw: object
):  # type: ignore[no-untyped-def]
    return build_snapshot(
        url=url, final_url=url, retrieved_at=kw.pop("retrieved_at", NOW), text=text,  # type: ignore[arg-type]
        extraction_method="trafilatura", extraction_quality=0.8, tool="test", raw=raw, **kw,  # type: ignore[arg-type]
    )  # fmt: skip


# ---------------------------------------------------------------- building


def test_build_normalises_text_hashes_it_and_derives_the_id() -> None:
    snapshot, text = make("  Hello\u200b world\r\n\r\n\r\n\r\nSecond line \u00a0here ")
    assert text == "Hello world\n\nSecond line here"
    assert snapshot.text_sha256 == sha256_hex(text) and snapshot.text_chars == len(text)
    assert (
        snapshot.text_ref
        == f"text/{snapshot.text_sha256[:2]}/{snapshot.text_sha256[2:4]}/{snapshot.text_sha256}.txt"
    )
    assert snapshot.snapshot_id == snapshot_id_for("https://a.example/x", snapshot.text_sha256)
    assert snapshot.raw_sha256 is None and snapshot.trust.value == "untrusted"


def test_ids_depend_on_url_and_text_only() -> None:
    a, _ = make(url="https://a.example/x")
    again, _ = make(
        url="https://a.example/x", retrieved_at=datetime(2030, 1, 1, tzinfo=UTC), title="Other"
    )
    other_url, _ = make(url="https://b.example/x")
    other_text, _ = make(text=ARTICLE + " More.")
    assert a.snapshot_id == again.snapshot_id
    assert len({a.snapshot_id, other_url.snapshot_id, other_text.snapshot_id}) == 3
    assert a.text_sha256 == other_url.text_sha256  # identical text, identical hash


def test_raw_bytes_are_hashed_and_referenced() -> None:
    snapshot, _ = make(raw=b"<html>raw</html>")
    assert snapshot.raw_sha256 == sha256_hex(b"<html>raw</html>") and snapshot.raw_bytes == 16
    assert (
        snapshot.raw_ref
        == f"raw/{snapshot.raw_sha256[:2]}/{snapshot.raw_sha256[2:4]}/{snapshot.raw_sha256}.bin"
    )  # type: ignore[index]


@pytest.mark.parametrize("empty", ["", "   ", "\n\t \u200b\u200b"])
def test_empty_text_cannot_be_snapshotted(empty: str) -> None:
    with pytest.raises(SnapshotError):
        make(empty)


# ---------------------------------------------------------------- stores (same contract)

StoreFactory = Callable[[Path], SnapshotStore]
FACTORIES: dict[str, StoreFactory] = {
    "memory": lambda tmp: InMemorySnapshotStore(),
    "file": lambda tmp: FileSnapshotStore(tmp / "snapshots"),
}


@pytest.fixture(params=sorted(FACTORIES))
def store(request: pytest.FixtureRequest, tmp_path: Path) -> SnapshotStore:
    return FACTORIES[request.param](tmp_path)


def test_put_then_read_back_everything(store: SnapshotStore) -> None:
    snapshot, text = make(raw=b"<p>raw</p>", title="T", author="A", language="en", query="q")
    assert store.put(snapshot, text, b"<p>raw</p>") == snapshot
    assert store.get(snapshot.snapshot_id) == snapshot
    assert store.get_text(snapshot.snapshot_id) == text
    assert store.get_raw(snapshot.snapshot_id) == b"<p>raw</p>"


def test_raw_is_none_when_not_stored(store: SnapshotStore) -> None:
    snapshot, text = make()
    store.put(snapshot, text)
    assert store.get_raw(snapshot.snapshot_id) is None


def test_put_is_idempotent_and_keeps_the_first_metadata(store: SnapshotStore) -> None:
    first, text = make(title="First", retrieved_at=NOW)
    later, _ = make(title="Second", retrieved_at=datetime(2027, 1, 1, tzinfo=UTC))
    assert store.put(first, text) == first
    assert store.put(later, text) == first  # append-only: the original record wins
    assert store.get(first.snapshot_id).title == "First"


def test_same_text_from_two_urls_gives_two_snapshots_and_one_text_blob(
    store: SnapshotStore, tmp_path: Path
) -> None:
    a, text = make(url="https://a.example/x")
    b, _ = make(url="https://b.example/y")
    store.put(a, text)
    store.put(b, text)
    assert a.snapshot_id != b.snapshot_id and a.text_ref == b.text_ref
    assert store.get_text(a.snapshot_id) == store.get_text(b.snapshot_id) == text
    if isinstance(store, FileSnapshotStore):
        assert len(list((store.root / "text").rglob("*.txt"))) == 1


def test_changed_text_for_the_same_url_is_a_new_snapshot(store: SnapshotStore) -> None:
    old, old_text = make(ARTICLE)
    new, new_text = make(ARTICLE.replace("25", "50"))
    store.put(old, old_text)
    store.put(new, new_text)
    assert old.snapshot_id != new.snapshot_id
    assert "25 basis" in store.get_text(old.snapshot_id) and "50 basis" in store.get_text(
        new.snapshot_id
    )


def test_unknown_ids_are_not_found(store: SnapshotStore) -> None:
    for call in (store.get, store.get_text, store.get_raw):
        with pytest.raises(SnapshotNotFound):
            call(uuid4())


@pytest.mark.parametrize(
    "case", ["wrong_text", "unnormalised", "wrong_id", "raw_missing", "raw_extra", "raw_mismatch"]
)
def test_put_refuses_inconsistent_input(store: SnapshotStore, case: str) -> None:
    raw = b"<p>x</p>"
    snapshot, text = make(raw=raw if case in ("raw_missing", "raw_mismatch") else None)
    args: dict[str, tuple[object, str, bytes | None]] = {
        "wrong_text": (snapshot, text + " extra", None),
        "unnormalised": (snapshot, text + "  \n\n\n", None),
        "wrong_id": (snapshot.model_copy(update={"snapshot_id": uuid4()}), text, None),
        "raw_missing": (snapshot, text, None),
        "raw_extra": (snapshot, text, raw),
        "raw_mismatch": (snapshot, text, b"different"),
    }
    with pytest.raises(SnapshotError):
        store.put(*args[case])  # type: ignore[arg-type]
    with pytest.raises(SnapshotNotFound):
        store.get(snapshot.snapshot_id)  # nothing was stored


def test_a_wrong_text_ref_is_refused(store: SnapshotStore) -> None:
    snapshot, text = make()
    with pytest.raises(SnapshotError):
        store.put(snapshot.model_copy(update={"text_ref": "text/00/00/evil.txt"}), text)


# ---------------------------------------------------------------- file store specifics


def test_file_layout_is_content_addressed(tmp_path: Path) -> None:
    store = FileSnapshotStore(tmp_path / "s")
    snapshot, text = make(raw=b"RAW")
    store.put(snapshot, text, b"RAW")
    sha = snapshot.text_sha256
    assert (store.root / "text" / sha[:2] / sha[2:4] / f"{sha}.txt").read_bytes() == text.encode(
        "utf-8"
    )
    assert (store.root / "raw" / snapshot.raw_sha256[:2] / snapshot.raw_sha256[2:4]).is_dir()  # type: ignore[index]
    assert (store.root / "meta" / f"{snapshot.snapshot_id}.json").is_file()
    assert not list(store.root.rglob(".tmp-*"))  # atomic writes leave no temporary files


def test_stored_text_is_exact_utf8_without_newline_translation(tmp_path: Path) -> None:
    store = FileSnapshotStore(tmp_path)
    snapshot, text = make("Line one\n\nLine \u201ctwo\u201d \u2014 caf\u00e9 \U0001f600")
    store.put(snapshot, text)
    assert (tmp_path / snapshot.text_ref).read_bytes() == text.encode("utf-8")
    assert b"\r" not in (tmp_path / snapshot.text_ref).read_bytes()


def test_snapshots_survive_a_new_store_instance(tmp_path: Path) -> None:
    snapshot, text = make(raw=b"R")
    FileSnapshotStore(tmp_path).put(snapshot, text, b"R")
    reopened = FileSnapshotStore(tmp_path)
    assert (
        reopened.get(snapshot.snapshot_id) == snapshot
        and reopened.get_text(snapshot.snapshot_id) == text
    )
    assert reopened.all_ids() == [snapshot.snapshot_id]


def test_modified_text_is_detected_on_read(tmp_path: Path) -> None:
    store = FileSnapshotStore(tmp_path)
    snapshot, text = make()
    store.put(snapshot, text)
    blob = tmp_path / snapshot.text_ref
    blob.write_bytes(text.replace("25", "52").encode("utf-8"))
    with pytest.raises(SnapshotCorrupt):
        store.get_text(snapshot.snapshot_id)
    with pytest.raises(SnapshotCorrupt):  # and no quote can be verified against it
        locate_in_snapshot(store, snapshot.snapshot_id, "25 basis points")


def test_modified_or_missing_raw_is_detected(tmp_path: Path) -> None:
    store = FileSnapshotStore(tmp_path)
    snapshot, text = make(raw=b"original")
    store.put(snapshot, text, b"original")
    raw_file = tmp_path / str(snapshot.raw_ref)
    raw_file.write_bytes(b"tampered")
    with pytest.raises(SnapshotCorrupt):
        store.get_raw(snapshot.snapshot_id)
    raw_file.unlink()
    with pytest.raises(SnapshotNotFound):
        store.get_raw(snapshot.snapshot_id)


def test_missing_text_blob_and_unreadable_metadata(tmp_path: Path) -> None:
    store = FileSnapshotStore(tmp_path)
    snapshot, text = make()
    store.put(snapshot, text)
    (tmp_path / snapshot.text_ref).unlink()
    with pytest.raises(SnapshotNotFound):
        store.get_text(snapshot.snapshot_id)
    (tmp_path / "meta" / f"{snapshot.snapshot_id}.json").write_text("{not json", encoding="utf-8")
    with pytest.raises(SnapshotCorrupt):
        store.get(snapshot.snapshot_id)


def test_a_snapshot_only_exists_once_complete(tmp_path: Path) -> None:
    """Metadata is written last: blobs without metadata (a crash) are invisible and repairable."""
    store = FileSnapshotStore(tmp_path)
    snapshot, text = make()
    blob = tmp_path / snapshot.text_ref
    blob.parent.mkdir(parents=True)
    blob.write_bytes(text.encode("utf-8"))  # simulated crash after the blob, before the metadata
    with pytest.raises(SnapshotNotFound):
        store.get(snapshot.snapshot_id)
    assert store.put(snapshot, text) == snapshot and store.get_text(snapshot.snapshot_id) == text


def test_all_ids_ignores_foreign_files(tmp_path: Path) -> None:
    store = FileSnapshotStore(tmp_path)
    assert store.all_ids() == []
    snapshot, text = make()
    store.put(snapshot, text)
    (tmp_path / "meta" / "notes.json").write_text("{}", encoding="utf-8")
    assert store.all_ids() == [snapshot.snapshot_id]


def test_blob_paths_are_built_only_from_valid_digests(tmp_path: Path) -> None:
    store = FileSnapshotStore(tmp_path)
    for bad in ("../../etc/passwd", "a" * 63, "A" * 64, "", "g" * 64):
        with pytest.raises(SnapshotError):
            store._blob_path("text/x", bad)


def test_the_store_creates_its_root_directory(tmp_path: Path) -> None:
    root = tmp_path / "deep" / "er" / "snapshots"
    FileSnapshotStore(root)
    assert root.is_dir()


def test_in_memory_corruption_is_detected() -> None:
    store = InMemorySnapshotStore()
    snapshot, text = make(raw=b"raw")
    store.put(snapshot, text, b"raw")
    store._text[snapshot.text_sha256] = text + "x"
    store._raw[str(snapshot.raw_sha256)] = b"other"
    with pytest.raises(SnapshotCorrupt):
        store.get_text(snapshot.snapshot_id)
    with pytest.raises(SnapshotCorrupt):
        store.get_raw(snapshot.snapshot_id)


# ---------------------------------------------------------------- quotes against the stored text


def test_a_quote_is_located_in_the_stored_text_and_verifies(store: SnapshotStore) -> None:
    snapshot, text = make()
    store.put(snapshot, text)
    span = locate_in_snapshot(
        store, snapshot.snapshot_id, "raised its benchmark interest rate by 25 basis points"
    )
    assert span is not None
    start, end = span
    assert verify_quote(store.get_text(snapshot.snapshot_id), text[start:end], start, end).ok


def test_typographic_variants_locate_to_the_stored_original(store: SnapshotStore) -> None:
    snapshot, text = make()
    store.put(snapshot, text)
    span = locate_in_snapshot(store, snapshot.snapshot_id, "The bank's governor told reporters")
    assert span is not None and text[span[0] : span[1]] == "The bank\u2019s governor told reporters"


def test_absent_quotes_are_not_found(store: SnapshotStore) -> None:
    snapshot, text = make()
    store.put(snapshot, text)
    assert (
        locate_in_snapshot(store, snapshot.snapshot_id, "rates were cut by 25 basis points") is None
    )


@settings(max_examples=150, suppress_health_check=[HealthCheck.function_scoped_fixture])
@given(st.text(min_size=1, max_size=300).filter(lambda t: normalize_document_text(t)))
def test_any_text_round_trips_and_every_slice_verifies(text: str) -> None:
    store = InMemorySnapshotStore()
    snapshot, stored = build_snapshot(
        url="https://p.example/x", final_url="https://p.example/x", retrieved_at=NOW, text=text,
        extraction_method="plain_text", extraction_quality=0.5, tool="t",
    )  # fmt: skip
    store.put(snapshot, stored)
    assert store.get_text(snapshot.snapshot_id) == stored == normalize_document_text(text)
    assert snapshot.text_sha256 == sha256_hex(stored)
    middle = max(1, len(stored) // 2)
    assert verify_quote(stored, stored[:middle], 0, middle).ok if stored[:middle].strip() else True


def test_ids_are_uuids_and_deterministic() -> None:
    first = snapshot_id_for("https://a.example/", "b" * 64)
    assert isinstance(first, UUID) and first == snapshot_id_for("https://a.example/", "b" * 64)
    assert first != snapshot_id_for("https://a.example/", "c" * 64)


def test_text_that_matches_its_hash_but_is_not_canonical_is_still_refused(
    store: SnapshotStore,
) -> None:
    """Messy text with a consistent hash is still refused by the canonical-form rule."""
    from meridian.schemas import Snapshot

    messy = "Messy   text\r\nwith  spaces \u200b"
    sha = sha256_hex(messy)
    snapshot = Snapshot(
        snapshot_id=snapshot_id_for("https://a.example/x", sha), url="https://a.example/x",
        final_url="https://a.example/x", retrieved_at=NOW, text_sha256=sha, text_chars=len(messy),
        text_ref=f"text/{sha[:2]}/{sha[2:4]}/{sha}.txt", extraction_method="plain_text",
        extraction_quality=0.5, tool="manual",
    )  # fmt: skip
    with pytest.raises(SnapshotError, match="normalised"):
        store.put(snapshot, messy)
