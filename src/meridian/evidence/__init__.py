"""Evidence utilities: quote verification, number grounding and source lineage analysis."""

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

__all__ = [
    "DerivationEdge",
    "LineagePolicy",
    "LineageResult",
    "OriginGroup",
    "QuoteCheck",
    "SourceDocument",
    "analyze_lineage",
    "anchor_to_sentence",
    "containment",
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
