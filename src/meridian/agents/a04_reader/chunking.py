"""Split a long document into pieces a small model can read (pure, deterministic)."""

from __future__ import annotations

import re

from meridian.evidence import sentence_spans

_PARAGRAPH = re.compile(r"\n\s*\n")


def _hard_split(text: str, start: int, end: int, limit: int) -> list[tuple[int, int]]:
    """Cut [start, end) into pieces of at most ``limit`` characters, at whitespace if possible."""
    pieces: list[tuple[int, int]] = []
    position = start
    while end - position > limit:
        cut = text.rfind(" ", position, position + limit)
        if cut <= position:
            cut = position + limit
        pieces.append((position, cut))
        position = cut
        while position < end and text[position].isspace():
            position += 1
    if position < end:
        pieces.append((position, end))
    return pieces


def _units(text: str, limit: int) -> list[tuple[int, int]]:
    """Paragraphs; a paragraph longer than ``limit`` becomes sentences, then hard pieces."""
    units: list[tuple[int, int]] = []
    start = 0
    bounds = [(m.start(), m.end()) for m in _PARAGRAPH.finditer(text)]
    for gap_start, gap_end in [*bounds, (len(text), len(text))]:
        if gap_start > start and text[start:gap_start].strip():
            if gap_start - start <= limit:
                units.append((start, gap_start))
            else:
                for s_start, s_end in sentence_spans(text[start:gap_start]):
                    units.extend(_hard_split(text, start + s_start, start + s_end, limit))
        start = gap_end
    return units


def split_chunks(text: str, max_chars: int) -> list[tuple[int, int]]:
    """Contiguous-in-order spans of ``text``, each at most ``max_chars`` long.

    Spans end at paragraph or sentence boundaries wherever possible, so a passage normally falls
    entirely inside one chunk (a passage that straddles a boundary is simply not found). Spans
    never overlap and, ignoring whitespace between them, together contain every character.
    """
    if max_chars < 1:
        raise ValueError("max_chars must be positive")
    chunks: list[tuple[int, int]] = []
    current: tuple[int, int] | None = None
    for start, end in _units(text, max_chars):
        if current is not None and end - current[0] <= max_chars:
            current = (current[0], end)
        else:
            if current is not None:
                chunks.append(current)
            current = (start, end)
    if current is not None:
        chunks.append(current)
    return chunks
