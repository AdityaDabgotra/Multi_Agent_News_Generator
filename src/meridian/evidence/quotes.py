"""Verbatim quote verification (blueprint 5.3 invariant 1).

Evidence is only accepted when its excerpt occurs *verbatim* in the stored snapshot text at the
recorded offsets. Snapshots are stored NFC-normalized by the extractor (S03), so offsets are
stable; the excerpt is NFC-normalized before comparison. No fuzzy matching is performed.
"""

from __future__ import annotations

import re
import unicodedata
from dataclasses import dataclass

from meridian.core.textutil import sha256_hex


def normalize_text(text: str) -> str:
    """Unicode NFC normalization, applied to both sides when comparing a quote with a snapshot.

    Snapshot text itself is canonicalised once, before hashing, by
    ``meridian.core.textutil.normalize_document_text`` (which includes NFC); after that it never
    changes, so offsets into it stay valid."""
    return unicodedata.normalize("NFC", text)


def sha256_text(text: str) -> str:
    return sha256_hex(text)


@dataclass(frozen=True, slots=True)
class QuoteCheck:
    ok: bool
    reason: str


def verify_quote(snapshot_text: str, excerpt: str, start: int, end: int) -> QuoteCheck:
    """Check that ``snapshot_text[start:end]`` equals ``excerpt`` exactly (after NFC)."""
    if not excerpt.strip():
        return QuoteCheck(False, "empty excerpt")
    if start < 0 or end <= start or end > len(snapshot_text):
        return QuoteCheck(False, "offsets out of range")
    if normalize_text(snapshot_text[start:end]) != normalize_text(excerpt):
        return QuoteCheck(False, "excerpt does not match snapshot at the given offsets")
    return QuoteCheck(True, "verbatim match")


# Typographic variants that models and article text routinely disagree on. Every entry maps ONE
# character to ONE character, so folding never changes string length and offsets stay valid.
_FOLD = str.maketrans(
    {
        "\u2018": "'",  # left single quotation mark
        "\u2019": "'",  # right single quotation mark / typographic apostrophe
        "\u201a": "'",
        "\u201b": "'",
        "\u201c": '"',  # left double quotation mark
        "\u201d": '"',  # right double quotation mark
        "\u201e": '"',
        "\u2010": "-",  # hyphen
        "\u2011": "-",  # non-breaking hyphen
        "\u2013": "-",  # en dash
        "\u2014": "-",  # em dash
        "\u2212": "-",  # minus sign
        "\u00a0": " ",  # no-break space
        "\u2009": " ",  # thin space
        "\u202f": " ",  # narrow no-break space
    }
)


def fold_typography(text: str) -> str:
    """Map typographic quotes, dashes and special spaces to plain ASCII (same length)."""
    return text.translate(_FOLD)


def _find(snapshot_text: str, needle: str) -> tuple[int, int] | None:
    index = snapshot_text.find(needle)
    if index >= 0:
        return index, index + len(needle)
    pattern = r"\s+".join(re.escape(token) for token in needle.split())
    match = re.search(pattern, snapshot_text)
    return None if match is None else (match.start(), match.end())


def locate_quote(snapshot_text: str, excerpt: str) -> tuple[int, int] | None:
    """Find an excerpt in a snapshot.

    Tried in order: exact match; whitespace-flexible match (runs of whitespace in the excerpt may
    match any run of whitespace in the snapshot, e.g. line wraps); then the same two after folding
    typographic quotes, dashes and special spaces to ASCII on both sides (a model typing ``bank's``
    for an article that says ``bank\u2019s``). Returned offsets always refer to the original
    snapshot text, so ``snapshot_text[start:end]`` is verbatim article text. ``verify_quote`` stays
    strictly exact; callers store the text found at the returned span, not the model's variant.
    """
    needle = excerpt.strip()
    if not needle:
        return None
    found = _find(snapshot_text, needle)
    if found is not None:
        return found
    return _find(fold_typography(snapshot_text), fold_typography(needle))


_SENTENCE_END = re.compile(r"(?<=[.!?])(?P<q>[\"')\]\u201d\u2019]*)(?P<ws>\s+)")
_WORD = re.compile(r"\w+", re.UNICODE)


def sentence_spans(text: str) -> list[tuple[int, int]]:
    """Offsets of sentences in ``text`` (split on newlines and on ., !, ? followed by space).

    Deliberately simple: abbreviations such as "Dr." can cause extra splits, which only makes
    anchoring stricter (a quote must still fit inside one piece).
    """
    spans: list[tuple[int, int]] = []
    line_start = 0
    for line in text.split("\n"):
        start = 0
        for match in _SENTENCE_END.finditer(line):
            end = match.end("q")
            if line[start:end].strip():
                spans.append((line_start + start, line_start + end))
            start = match.end()
        if line[start:].strip():
            spans.append((line_start + start, line_start + len(line)))
        line_start += len(line) + 1
    trimmed: list[tuple[int, int]] = []
    for begin, finish in spans:
        chunk = text[begin:finish]
        begin += len(chunk) - len(chunk.lstrip())
        finish -= len(chunk) - len(chunk.rstrip())
        if finish > begin:
            trimmed.append((begin, finish))
    return trimmed


def anchor_to_sentence(
    snapshot_text: str, quote: str, *, min_overlap: float = 0.8, min_tokens: int = 4
) -> tuple[int, int] | None:
    """Fallback for a quote that is NOT an exact copy: find the article sentence that contains at
    least ``min_overlap`` of the quote's distinct words and return that sentence's span.

    The returned span is always real, verbatim article text, so the evidence invariant still
    holds; what is relaxed is only the claim of *which* words the model copied. Quotes shorter
    than ``min_tokens`` words never anchor (too little to judge), and a quote whose words are not
    concentrated in one sentence (an invented claim) returns None.
    """
    quote_tokens = {t.lower() for t in _WORD.findall(quote)}
    if len(quote_tokens) < min_tokens:
        return None
    best: tuple[float, int, int] | None = None
    for start, end in sentence_spans(snapshot_text):
        sentence_tokens = {t.lower() for t in _WORD.findall(snapshot_text[start:end])}
        score = len(quote_tokens & sentence_tokens) / len(quote_tokens)
        if score >= min_overlap and (best is None or score > best[0]):
            best = (score, start, end)
    return None if best is None else (best[1], best[2])
