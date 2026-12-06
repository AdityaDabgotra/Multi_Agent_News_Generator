"""Evidence utilities: quote, number and date checks, snapshots, and source lineage analysis."""

from meridian.evidence.dates import date_problems
from meridian.evidence.lineage import (
    DerivationEdge,
    LineagePolicy,
    LineageResult,
    OriginGroup,
    SourceDocument,
    analyze_lineage,
    containment,
    normalize_tokens,
    shingles,
)
from meridian.evidence.numbers import extract_numbers, strip_dates, ungrounded_numbers
from meridian.evidence.quotes import (
    QuoteCheck,
    anchor_to_sentence,
    fold_typography,
    locate_quote,
    normalize_text,
    sentence_spans,
    sha256_text,
    verify_quote,
)
from meridian.evidence.snapshots import (
    FileSnapshotStore,
    InMemorySnapshotStore,
    SnapshotCorrupt,
    SnapshotError,
    SnapshotNotFound,
    SnapshotStore,
    build_snapshot,
    locate_in_snapshot,
    snapshot_id_for,
)

__all__ = [
    "FileSnapshotStore",
    "InMemorySnapshotStore",
    "SnapshotCorrupt",
    "SnapshotError",
    "SnapshotNotFound",
    "SnapshotStore",
    "build_snapshot",
    "locate_in_snapshot",
    "snapshot_id_for",
    "DerivationEdge",
    "LineagePolicy",
    "LineageResult",
    "OriginGroup",
    "QuoteCheck",
    "SourceDocument",
    "analyze_lineage",
    "anchor_to_sentence",
    "containment",
    "date_problems",
    "extract_numbers",
    "fold_typography",
    "locate_quote",
    "normalize_text",
    "normalize_tokens",
    "sentence_spans",
    "sha256_text",
    "shingles",
    "strip_dates",
    "ungrounded_numbers",
    "verify_quote",
]
