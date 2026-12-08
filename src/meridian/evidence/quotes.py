"""Verbatim quote verification (blueprint 5.3 invariant 1).

Evidence is only accepted when its excerpt occurs *verbatim* in the stored snapshot text at the
recorded offsets. Snapshots are stored NFC-normalized by the extractor (S03), so offsets are
stable; the excerpt is NFC-normalized before comparison. No fuzzy matching is performed.
"""

from __future__ import annotations

import re
import unicodedata
from dataclasses import dataclass
from difflib import SequenceMatcher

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
        "\u00b4": "'",  # acute accent used as an apostrophe
        "\u0060": "'",  # grave accent / backtick used as an apostrophe
        "\u2032": "'",  # prime
        "\u2033": '"',  # double prime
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


_WORDS = re.compile(r"\w+")  # punctuation-free words, so quote marks never hide a match
MAX_DIFFERENCES = 8
MAX_GAP_WORDS = 3  # matched word runs further apart than this are not one passage
MERGE_CHARS = 12  # differences closer than this are reported together


@dataclass(frozen=True)
class MismatchReport:
    """Why a quote was not found: the closest region of the stored text and how it differs."""

    excerpt_words: int
    matched_words: int  # quote words found, in order, near the best match
    longest_run: int  # longest run of consecutive quote words found verbatim
    window: str  # the stored text around the best match (original characters), "" if none
    window_start: int
    window_end: int
    differences: tuple[str, ...]  # human-readable, at most ``MAX_DIFFERENCES``


def _context(text: str, start: int, end: int, size: int = 12) -> str:
    return text[max(0, start - size) : min(len(text), end + size)]


def describe_mismatch(text: str, excerpt: str, context: int = 60) -> MismatchReport | None:
    """Find the region of ``text`` closest to ``excerpt`` and list the differences.

    Diagnostic only (never used to accept evidence): comparison folds typography and works on
    whitespace-separated words, so it points at the real cause of a failed verbatim match, for
    example an inserted space before ``'s``, a changed word, or a passage that is simply missing.
    Returns None when the excerpt has no words.
    """
    folded_text, folded_excerpt = fold_typography(text), fold_typography(excerpt)
    ex_words = _WORDS.findall(folded_excerpt)
    if not ex_words:
        return None
    spans = [(m.group(), m.start(), m.end()) for m in _WORDS.finditer(folded_text)]
    matcher = SequenceMatcher(None, [w for w, _, _ in spans], ex_words, autojunk=False)
    blocks = [b for b in matcher.get_matching_blocks() if b.size > 0]
    if not blocks:
        return MismatchReport(len(ex_words), 0, 0, "", 0, 0, ())
    anchor = max(blocks, key=lambda b: b.size)
    ordered = sorted(blocks, key=lambda b: b.a)
    position = ordered.index(anchor)
    first_i = last_i = position
    while (
        first_i > 0
        and ordered[first_i].a - (ordered[first_i - 1].a + ordered[first_i - 1].size)
        <= MAX_GAP_WORDS
    ):
        first_i -= 1
    while (
        last_i < len(ordered) - 1
        and ordered[last_i + 1].a - (ordered[last_i].a + ordered[last_i].size) <= MAX_GAP_WORDS
    ):
        last_i += 1
    cluster = ordered[first_i : last_i + 1]
    lo, hi = cluster[0].a, cluster[-1].a + cluster[-1].size
    region_start, region_end = spans[lo][1], spans[hi - 1][2]
    window_start, window_end = max(0, region_start - context), min(len(text), region_end + context)
    region_text = folded_text[region_start:region_end]
    ops = [
        op
        for op in SequenceMatcher(None, region_text, folded_excerpt, autojunk=False).get_opcodes()
        if op[0] != "equal"
    ]
    merged: list[list[int]] = []
    for _op, i1, i2, j1, j2 in ops:  # one message per nearby cluster of changes
        if merged and i1 - merged[-1][1] <= MERGE_CHARS:
            merged[-1][1], merged[-1][3] = i2, j2
        else:
            merged.append([i1, i2, j1, j2])
    stored_region = text[region_start:region_end]
    differences = tuple(
        f"stored {_context(stored_region, i1, i2)!r} but your quote has "
        f"{_context(excerpt, j1, j2)!r}"
        for i1, i2, j1, j2 in merged
    )[:MAX_DIFFERENCES]
    return MismatchReport(
        excerpt_words=len(ex_words),
        matched_words=sum(b.size for b in cluster),
        longest_run=anchor.size,
        window=text[window_start:window_end],
        window_start=window_start,
        window_end=window_end,
        differences=differences,
    )
