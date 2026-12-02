"""Number grounding: every number in a claim must also appear in the text it was drawn from.

Why this exists (real observation, 2026-12-02): a 4B model turned "25 basis points" into
"2.5 percentage points" in the claim text while quoting the source sentence correctly. The quote
check passed, so the distorted claim would have been verified against the wrong figure. Numbers
are the cheapest thing to check deterministically, so we check them in code.

Rules (deliberately conservative: a false drop is visible with ``extract --verbose``; a silently
wrong number is not):

* Only digit numbers in the CLAIM are required to be grounded. Number words ("two") in a claim are
  not checked, because words such as "one" are too ambiguous ("no one").
* Number words ``zero``..``twenty`` in the SOURCE count as the digit they stand for, so a claim
  that writes "2" is grounded by a source that says "two".
* Dates are not checked: ISO dates, "10 November 2026", "November 10, 2026", "October 2026" and
  bare years 1900-2100 are removed from the claim first, because converting "Tuesday" into an
  absolute date (as the extraction prompt asks) legitimately introduces numbers. Consequence: a
  wrong YEAR or DAY in a claim is not caught here.
* Numbers are compared by value: ``1,000`` equals ``1000`` and ``4.10`` equals ``4.1``; ``25`` is
  NOT ``2.5``. Unit conversions and magnitude words ("2 million" vs "2,000,000") are not
  understood and count as ungrounded.
"""

from __future__ import annotations

import re
from decimal import Decimal, InvalidOperation

_MONTHS = (
    r"(?:January|February|March|April|May|June|July|August|September|October|November|December"
    r"|Jan|Feb|Mar|Apr|Jun|Jul|Aug|Sept|Sep|Oct|Nov|Dec)\.?"
)
_DATE_PATTERNS = [
    re.compile(r"\b\d{4}-\d{2}(?:-\d{2})?\b"),  # 2026-11-10, 2026-11
    re.compile(rf"\b\d{{1,2}}(?:st|nd|rd|th)?\s+(?:of\s+)?{_MONTHS}(?:,?\s+\d{{4}})?"),
    re.compile(rf"\b{_MONTHS}\s+\d{{1,2}}(?:st|nd|rd|th)?\b(?:,?\s+\d{{4}})?"),
    re.compile(rf"\b{_MONTHS}\s+\d{{4}}\b"),
]
_YEAR = re.compile(r"(?<![\w.,])(?:19\d{2}|20\d{2}|2100)(?![\w]|[.,]\d)")
_NUMBER = re.compile(r"(?<![\w.])\d[\d,]*(?:\.\d+)?")

_NUMBER_WORDS = (
    "zero one two three four five six seven eight nine ten "
    "eleven twelve thirteen fourteen fifteen sixteen seventeen eighteen nineteen twenty"
)
_WORD_NUMBERS = {word: str(value) for value, word in enumerate(_NUMBER_WORDS.split())}
_WORD = re.compile(r"[A-Za-z]+")


def _canonical(token: str) -> str:
    """Canonical text of a number token: no thousands commas, no trailing zeros."""
    cleaned = token.replace(",", "").rstrip(".")
    try:
        value = Decimal(cleaned)
    except InvalidOperation:
        return cleaned
    text = format(value.normalize(), "f")
    return text


def strip_dates(text: str) -> str:
    """Replace date expressions (and bare years) with a space."""
    for pattern in _DATE_PATTERNS:
        text = pattern.sub(" ", text)
    return _YEAR.sub(" ", text)


def extract_numbers(text: str) -> list[str]:
    """Canonical digit numbers in ``text``, in order of first appearance, without duplicates."""
    seen: dict[str, None] = {}
    for match in _NUMBER.finditer(text):
        seen.setdefault(_canonical(match.group()), None)
    return list(seen)


def _source_numbers(source_text: str) -> set[str]:
    numbers = set(extract_numbers(source_text))
    numbers.update(extract_numbers(strip_dates(source_text)))
    for word in _WORD.findall(source_text):
        mapped = _WORD_NUMBERS.get(word.lower())
        if mapped is not None:
            numbers.add(mapped)
    return numbers


def ungrounded_numbers(claim_text: str, source_text: str) -> list[str]:
    """Numbers that appear in ``claim_text`` (dates excluded) but nowhere in ``source_text``."""
    claim_numbers = extract_numbers(strip_dates(claim_text))
    if not claim_numbers:
        return []
    known = _source_numbers(source_text)
    return [n for n in claim_numbers if n not in known]
