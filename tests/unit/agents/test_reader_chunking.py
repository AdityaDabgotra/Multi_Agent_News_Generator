"""Document chunking for the passage reader (pure)."""

import pytest
from hypothesis import given, settings
from hypothesis import strategies as st

from meridian.agents.a04_reader import split_chunks


def squash(text: str) -> str:
    return "".join(text.split())


def test_a_short_document_is_one_chunk_covering_it() -> None:
    text = "First paragraph here.\n\nSecond paragraph here."
    assert split_chunks(text, 1000) == [(0, len(text))]


def test_paragraphs_are_grouped_up_to_the_limit_and_never_cut_in_the_middle() -> None:
    paragraphs = [f"Paragraph number {i} has some words in it." for i in range(6)]
    text = "\n\n".join(paragraphs)
    chunks = split_chunks(text, 100)
    assert len(chunks) > 1
    for start, end in chunks:
        piece = text[start:end]
        assert len(piece) <= 100
        assert all(p in paragraphs for p in piece.split("\n\n"))  # whole paragraphs only


def test_an_oversized_paragraph_is_cut_at_sentences_then_words() -> None:
    sentence = "The committee met on Tuesday and discussed the rate decision at length. "
    text = sentence * 12
    chunks = split_chunks(text, 160)
    assert all(end - start <= 160 for start, end in chunks)
    assert squash("".join(text[s:e] for s, e in chunks)) == squash(text)
    assert all(text[s:e].rstrip().endswith(".") for s, e in chunks)  # cut at sentence ends


def test_a_single_endless_token_is_hard_split() -> None:
    text = "x" * 250
    chunks = split_chunks(text, 100)
    assert [e - s for s, e in chunks] == [100, 100, 50]


def test_empty_and_whitespace_documents_have_no_chunks() -> None:
    assert split_chunks("", 100) == [] and split_chunks("  \n\n  ", 100) == []


def test_a_non_positive_limit_is_a_programming_error() -> None:
    with pytest.raises(ValueError):
        split_chunks("text", 0)


@settings(max_examples=150, deadline=None)
@given(st.text(max_size=600), st.integers(min_value=1, max_value=200))
def test_chunks_are_ordered_bounded_and_lose_no_visible_text(text: str, limit: int) -> None:
    chunks = split_chunks(text, limit)
    previous_end = 0
    for start, end in chunks:
        assert previous_end <= start < end <= len(text)
        assert end - start <= limit
        previous_end = end
    assert squash("".join(text[s:e] for s, e in chunks)) == squash(text)
