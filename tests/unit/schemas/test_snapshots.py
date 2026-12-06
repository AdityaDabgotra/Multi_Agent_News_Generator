"""The Snapshot metadata model."""

from datetime import UTC, datetime
from uuid import uuid4

import pytest
from pydantic import ValidationError

from meridian.schemas import Snapshot, Trust

SHA = "a" * 64
NOW = datetime(2026, 12, 5, 12, 0, tzinfo=UTC)


def make(**overrides: object) -> Snapshot:
    fields: dict[str, object] = {
        "snapshot_id": uuid4(), "url": "https://a.example/x", "final_url": "https://a.example/x",
        "retrieved_at": NOW, "text_sha256": SHA, "text_chars": 10, "text_ref": "text/aa/aa/x.txt",
        "extraction_method": "trafilatura", "extraction_quality": 0.5, "tool": "t",
    }  # fmt: skip
    return Snapshot.model_validate(fields | overrides)


def test_a_minimal_snapshot_is_valid_and_untrusted_by_default() -> None:
    snapshot = make()
    assert snapshot.trust is Trust.UNTRUSTED and snapshot.raw_sha256 is None


@pytest.mark.parametrize(
    "bad",
    [
        {"text_sha256": "A" * 64}, {"text_sha256": "abc"}, {"text_chars": 0},
        {"extraction_quality": 1.1}, {"extraction_quality": -0.1}, {"extraction_method": "ocr"},
        {"retrieved_at": datetime(2026, 1, 1)}, {"http_status": 99}, {"http_status": 600},
        {"unknown": 1}, {"published_at": datetime(2026, 1, 1)},
    ],
)  # fmt: skip
def test_invalid_snapshots_are_rejected(bad: dict[str, object]) -> None:
    with pytest.raises(ValidationError):
        make(**bad)


def test_raw_fields_must_be_given_together_or_not_at_all() -> None:
    assert make(raw_sha256=SHA, raw_ref="raw/x", raw_bytes=5).raw_bytes == 5
    for partial in (
        {"raw_sha256": SHA},
        {"raw_ref": "raw/x"},
        {"raw_bytes": 5},
        {"raw_sha256": SHA, "raw_ref": "r"},
    ):
        with pytest.raises(ValidationError):
            make(**partial)


def test_json_round_trip_is_lossless() -> None:
    snapshot = make(title="T", author="A", published_at=NOW, language="en", query="q")
    assert Snapshot.model_validate_json(snapshot.model_dump_json()) == snapshot
