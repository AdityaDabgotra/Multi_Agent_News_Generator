"""Evidence utilities: quote verification and source lineage (independence) analysis."""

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
from meridian.evidence.quotes import (
    QuoteCheck,
    anchor_to_sentence,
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
    "locate_quote",
    "normalize_text",
    "normalize_tokens",
    "sentence_spans",
    "sha256_text",
    "shingles",
    "verify_quote",
]
