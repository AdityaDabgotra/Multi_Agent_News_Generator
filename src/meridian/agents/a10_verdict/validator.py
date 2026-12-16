"""Deterministic validator for A10 LLM-written justifications."""

from __future__ import annotations

import re
from collections.abc import Collection
from uuid import UUID

from meridian.schemas import Label

_URL_RE = re.compile(r"(?:https?://|www\.)\S+", re.IGNORECASE)
_UUID_RE = re.compile(
    r"\b[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}\b",
    re.IGNORECASE,
)
_BRACKET_REF_RE = re.compile(r"\[([A-Za-z0-9_-]{3,40})\]")
_INJECTION_RE = re.compile(r"</?untrusted_document|ignore previous instructions", re.IGNORECASE)

# Labels whose literal phrase contradicts a different chosen label.
_LABEL_PHRASES: dict[Label, tuple[str, ...]] = {
    Label.STRONGLY_SUPPORTED: ("strongly supported", "strongly_supported"),
    Label.SUPPORTED: ("supported",),
    Label.PARTIALLY_SUPPORTED: ("partially supported", "partially_supported"),
    Label.CONTRADICTED: ("contradicted", "debunked", "proven false"),
    Label.MIXED_EVIDENCE: ("mixed evidence", "mixed_evidence"),
    Label.INSUFFICIENT_EVIDENCE: ("insufficient evidence", "insufficient_evidence"),
    Label.UNVERIFIED: ("unverified",),
    Label.OUTDATED_OR_MISLEADING_CONTEXT: (
        "outdated or misleading context",
        "outdated_or_misleading_context",
    ),
}

_OVERCLAIM_FOR_NON_SUPPORT = re.compile(
    r"\b(proven true|confirmed as true|definitely true|conclusively true)\b",
    re.IGNORECASE,
)


def validate_justification(
    text: str,
    *,
    label: Label,
    allowed_evidence_ids: Collection[UUID],
) -> tuple[bool, str | None]:
    """Validate LLM-written justification: no foreign IDs, no URLs, no label contradiction."""
    cleaned = " ".join(text.split())
    if len(cleaned) < 15:
        return False, "justification is empty or too short"
    if _URL_RE.search(cleaned):
        return False, "justification must not contain URLs"
    if _INJECTION_RE.search(cleaned):
        return False, "justification contains untrusted-delimiter or injection text"

    allowed_strs = {str(uid).lower() for uid in allowed_evidence_ids}
    allowed_short = {s[:8] for s in allowed_strs}

    for raw_uuid in _UUID_RE.findall(cleaned):
        if raw_uuid.lower() not in allowed_strs:
            return False, f"justification cites unknown evidence UUID {raw_uuid}"

    for token in _BRACKET_REF_RE.findall(cleaned):
        low = token.lower()
        if low in allowed_strs or low in allowed_short:
            continue
        # Reject unknown bracketed evidence-style references (e.g. [E-99] or [abc123]).
        if low.startswith("e-") or len(low) >= 6:
            return False, f"justification cites unknown reference [{token}]"

    lowered = cleaned.lower()
    if label not in (
        Label.STRONGLY_SUPPORTED,
        Label.SUPPORTED,
    ) and _OVERCLAIM_FOR_NON_SUPPORT.search(lowered):
        return False, f"justification overclaims certainty for label {label.value}"

    # Check if another mutually incompatible label phrase appears verbatim.
    for other_label, phrases in _LABEL_PHRASES.items():
        if other_label is label:
            continue
        # Do not flag "supported" inside "strongly supported" or "partially supported"
        # when the chosen label already contains the word "supported".
        if other_label is Label.SUPPORTED and label in (
            Label.STRONGLY_SUPPORTED,
            Label.PARTIALLY_SUPPORTED,
        ):
            continue
        for phrase in phrases:
            if re.search(rf"\b{re.escape(phrase)}\b", lowered):
                # Allow "not supported" / "not strongly supported" when label is non-support
                if re.search(rf"\bnot\s+{re.escape(phrase)}\b", lowered):
                    continue
                return False, f"justification asserts conflicting label {other_label.value!r}"

    return True, None
