"""Citation-scoped deterministic number check for Quick drafts (no model calls).

Extracts every number in the headline and each paragraph (after stripping inline source citation
brackets such as ``[1]``, ``[1, 2]``, ``[1-3]``) and checks whether it appears in the cited
sources. Handles formatting variations such as:

* ``10,332`` vs ``10332`` vs ``$10,332`` (and Indian commas like ``1,00,000``)
* ``30%`` vs ``30 percent`` vs ``30 per cent``
* ``4.10`` vs ``4.1``
* ordinals such as ``130th`` vs ``130``
* number words ``zero``..``twenty`` in the source text

Years and dates are NOT stripped here so hallucinated years or dates (e.g. 2025 vs 2026) can
also be surfaced in "Check before publishing".
"""

from __future__ import annotations

import re
from collections.abc import Sequence

from pydantic import Field

from meridian.evidence.numbers import _WORD, _WORD_NUMBERS, _canonical
from meridian.schemas import MeridianModel

# Inline citation markers such as [1], [1, 2], [1; 3], [1-3], [1–3]
_CITATION_BRACKET_RE = re.compile(
    r"\[\s*(\d{1,6}(?:\s*[-–]\s*\d{1,6})?(?:\s*[,;]\s*\d{1,6}(?:\s*[-–]\s*\d{1,6})?)*)\s*\]"
)
_RANGE_PART_RE = re.compile(r"(\d+)\s*[-–]\s*(\d+)")

# Matches a number with optional currency symbol and optional percent / ordinal marker.
_NUM_TOKEN_RE = re.compile(
    r"(?<![\w.])(?P<cur>[$₹€£¥])?\s?(?P<num>\d[\d,]*(?:\.\d+)?)"
    r"(?P<pct>\s*(?:%|per\s+cent\b|percent(?:age(?:\s+points?)?)?\b))?"
    r"(?P<ord>(?:st|nd|rd|th)\b)?",
    re.IGNORECASE,
)


class NumberToken(MeridianModel):
    raw: str
    canonical: str
    is_percent: bool = False


class NumberCheckFlag(MeridianModel):
    location: str  # "headline" or "paragraph N"
    value: str  # raw token as written in the article (e.g. "$10,332", "30%")
    canonical: str
    cited_sources: list[int] = Field(default_factory=list)
    reason: str
    excerpt: str = ""


def extract_citations(text: str) -> list[int]:
    """Return sorted unique 1-based source numbers cited in ``text`` via ``[...]`` brackets."""
    found: set[int] = set()
    for match in _CITATION_BRACKET_RE.finditer(text):
        body = match.group(1)
        for part in re.split(r"[,;]", body):
            part = part.strip()
            rng = _RANGE_PART_RE.fullmatch(part)
            if rng:
                start, end = int(rng.group(1)), int(rng.group(2))
                if start <= end and end - start <= 20:
                    found.update(range(start, end + 1))
            elif part.isdigit():
                found.add(int(part))
    return sorted(found)


def strip_citations(text: str) -> str:
    """Remove inline citation brackets like ``[1]`` or ``[1, 2]`` from text."""
    return _CITATION_BRACKET_RE.sub(" ", text)


def extract_number_tokens(text: str) -> list[NumberToken]:
    """Extract unique numeric tokens preserving currency/percent display text."""
    seen: dict[tuple[str, bool], NumberToken] = {}
    for match in _NUM_TOKEN_RE.finditer(text):
        raw = match.group(0).strip()
        num_part = match.group("num")
        is_pct = bool(match.group("pct"))
        canonical = _canonical(num_part)
        # Keep display text clean for percent words (e.g. "30%", "30 percent").
        display = re.sub(r"\s+", " ", raw)
        key = (canonical, is_pct)
        if key not in seen:
            seen[key] = NumberToken(raw=display, canonical=canonical, is_percent=is_pct)
    return list(seen.values())


def _source_number_index(source_text: str) -> tuple[set[str], set[str]]:
    """Return ``(all_numbers, percent_numbers)`` found in ``source_text``."""
    all_nums: set[str] = set()
    pct_nums: set[str] = set()
    for tok in extract_number_tokens(source_text):
        all_nums.add(tok.canonical)
        if tok.is_percent:
            pct_nums.add(tok.canonical)
    # Also recognize spelled-out small numbers in the source (zero..twenty).
    for word in _WORD.findall(source_text):
        mapped = _WORD_NUMBERS.get(word.lower())
        if mapped is not None:
            all_nums.add(mapped)
    # Recognize "thirty percent" / "ten per cent" only for zero..twenty words.
    for match in re.finditer(
        r"\b([A-Za-z]+)\s*(?:%|per\s+cent\b|percent\b)", source_text, re.IGNORECASE
    ):
        mapped = _WORD_NUMBERS.get(match.group(1).lower())
        if mapped is not None:
            pct_nums.add(mapped)
    return all_nums, pct_nums


def _excerpt_around(text: str, needle: str, radius: int = 55) -> str:
    idx = text.find(needle)
    if idx < 0:
        return " ".join(text.split())[: radius * 2]
    start = max(0, idx - radius)
    end = min(len(text), idx + len(needle) + radius)
    snippet = " ".join(text[start:end].split())
    if start > 0:
        snippet = "..." + snippet
    if end < len(text):
        snippet = snippet + "..."
    return snippet


def check_quick_draft_numbers(
    headline: str,
    paragraphs: Sequence[str],
    source_texts: Sequence[str],
) -> list[NumberCheckFlag]:
    """Flag numbers in headline/paragraphs that do not appear in their cited sources.

    ``source_texts`` is 0-indexed internally corresponding to 1-based citations ``[1]..[N]``.
    """
    n_sources = len(source_texts)
    indexes = [_source_number_index(text) for text in source_texts]
    all_union_nums: set[str] = set().union(*(pair[0] for pair in indexes)) if indexes else set()
    all_union_pct: set[str] = set().union(*(pair[1] for pair in indexes)) if indexes else set()

    flags: list[NumberCheckFlag] = []

    def _check_block(
        location: str,
        raw_text: str,
        *,
        is_headline: bool = False,
    ) -> None:
        cited = extract_citations(raw_text)
        body = strip_citations(raw_text)
        tokens = extract_number_tokens(body)

        invalid = [c for c in cited if c < 1 or c > n_sources]
        for bad in invalid:
            flags.append(
                NumberCheckFlag(
                    location=location,
                    value=f"[{bad}]",
                    canonical=str(bad),
                    cited_sources=cited,
                    reason=f"Citation [{bad}] does not match any selected source (1-{n_sources}).",
                    excerpt=_excerpt_around(raw_text, f"[{bad}]"),
                )
            )
        valid_cited = [c for c in cited if 1 <= c <= n_sources]

        if not tokens:
            return

        if valid_cited:
            known_nums: set[str] = set()
            known_pct: set[str] = set()
            for idx in valid_cited:
                s_nums, s_pct = indexes[idx - 1]
                known_nums.update(s_nums)
                known_pct.update(s_pct)
            cited_label = ", ".join(f"[{c}]" for c in valid_cited)
        elif is_headline:
            known_nums = all_union_nums
            known_pct = all_union_pct
            cited_label = "the selected sources"
        else:
            known_nums = set()
            known_pct = set()
            cited_label = ""

        for tok in tokens:
            if not valid_cited and not is_headline:
                flags.append(
                    NumberCheckFlag(
                        location=location,
                        value=tok.raw,
                        canonical=tok.canonical,
                        cited_sources=[],
                        reason=(
                            f"Number '{tok.raw}' appears in a paragraph with no source citation."
                        ),
                        excerpt=_excerpt_around(raw_text, tok.raw),
                    )
                )
                continue
            if tok.is_percent:
                found = tok.canonical in known_pct
                if not found and tok.canonical in known_nums:
                    flags.append(
                        NumberCheckFlag(
                            location=location,
                            value=tok.raw,
                            canonical=tok.canonical,
                            cited_sources=valid_cited,
                            reason=(
                                f"'{tok.raw}' is written as a percentage, "
                                f"but {cited_label} only has '{tok.canonical}' without '%'."
                            ),
                            excerpt=_excerpt_around(raw_text, tok.raw),
                        )
                    )
                    continue
            else:
                found = tok.canonical in known_nums
            if not found:
                flags.append(
                    NumberCheckFlag(
                        location=location,
                        value=tok.raw,
                        canonical=tok.canonical,
                        cited_sources=valid_cited,
                        reason=f"Number '{tok.raw}' was not found in {cited_label}.",
                        excerpt=_excerpt_around(raw_text, tok.raw),
                    )
                )

    _check_block("headline", headline, is_headline=True)
    for i, para in enumerate(paragraphs, start=1):
        _check_block(f"paragraph {i}", para, is_headline=False)
    return flags
