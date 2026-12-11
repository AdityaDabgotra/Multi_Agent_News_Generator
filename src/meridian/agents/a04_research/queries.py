"""Deterministic search queries for a claim (no model involved)."""

from __future__ import annotations

import re

_WORD = re.compile(r"[\w'\u2019-]+", re.UNICODE)
_STOP = frozenset(
    [
        "that",
        "this",
        "with",
        "from",
        "have",
        "been",
        "were",
        "will",
        "would",
        "could",
        "should",
        "their",
        "there",
        "which",
        "about",
        "after",
        "before",
        "while",
        "where",
        "when",
        "what",
        "than",
        "then",
        "them",
        "they",
        "also",
        "into",
        "over",
        "only",
        "more",
        "most",
        "such",
        "some",
        "said",
        "says",
        "say",
        "has",
        "had",
        "its",
        "was",
        "are",
        "for",
        "and",
        "the",
        "but",
        "not",
        "you",
        "your",
        "our",
        "out",
        "can",
        "may",
        "might",
        "been",
        "being",
        "does",
        "did",
        "done",
        "very",
        "just",
        "like",
        "both",
        "each",
        "other",
        "another",
        "because",
        "through",
        "during",
        "against",
        "between",
        "under",
    ]
)
MAX_QUERY_CHARS = 250
MAX_KEYWORDS = 8
SUFFIXES = ("official statement", "denied", "confirmed", "report")


def _clip(text: str) -> str:
    if len(text) <= MAX_QUERY_CHARS:
        return text
    cut = text.rfind(" ", 0, MAX_QUERY_CHARS)
    return text[: cut if cut > 0 else MAX_QUERY_CHARS]


def keywords(claim_text: str) -> list[str]:
    """Distinct content words and numbers of the claim, in order (at most ``MAX_KEYWORDS``)."""
    found: list[str] = []
    for token in _WORD.findall(claim_text):
        word = token.strip("'\u2019-")
        lower = word.lower()
        keep = (len(word) >= 4 and lower not in _STOP) or any(c.isdigit() for c in word)
        if keep and lower not in (w.lower() for w in found):
            found.append(word)
        if len(found) == MAX_KEYWORDS:
            break
    return found


def build_queries(claim_text: str, count: int) -> list[str]:
    """Up to ``count`` distinct queries: the claim itself, its keywords, then the keywords with a
    suffix that steers toward primary statements, denials, confirmations and reports."""
    if count < 1:
        raise ValueError("count must be at least 1")
    cleaned = _clip(" ".join(claim_text.split()))
    words = keywords(claim_text)
    candidates = [cleaned]
    if words:
        base = " ".join(words)
        candidates.append(base)
        candidates.extend(f"{base} {suffix}" for suffix in SUFFIXES)
    unique: list[str] = []
    for query in candidates:
        if query and query.lower() not in (u.lower() for u in unique):
            unique.append(query)
    return unique[:count]
