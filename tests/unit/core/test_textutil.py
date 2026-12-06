# ruff: noqa: E501  (long literals in this test module)
"""Canonical document text and hashing (the text every snapshot, hash and quote offset refers to)."""

import unicodedata

import pytest
from hypothesis import given
from hypothesis import strategies as st

from meridian.core.textutil import clean_text, normalize_document_text, sha256_hex


@pytest.mark.parametrize(
    ("raw", "expected"),
    [
        ("a\r\nb\rc\nd", "a\nb\nc\nd"),  # all line-ending styles become \n
        ("one\x0btwo\x0cthree\u2028four\u2029five\u0085six", "one\ntwo\nthree\nfour\nfive\nsix"),
        ("foo\u200bbar", "foobar"),  # zero-width space vanishes: one word stays one word
        ("foo\u00adbar", "foobar"),  # soft hyphen
        ("a\ufeffb\u202ec\u2066d", "abcd"),  # BOM and bidi controls
        ("a\u00a0b\u2009c\u3000d\u202fe", "a b c d e"),  # exotic spaces become plain spaces
        ("a\x00b\x07c\x1fd\x7fe", "a b c d e"),  # other control characters become spaces
        ("a   b\t\tc \t d", "a b c d"),  # runs of spaces and tabs collapse
        ("line one   \nline two\t\n", "line one\nline two"),  # trailing spaces removed
        ("  leading and trailing  \n\n", "leading and trailing"),
        ("p1\n\n\n\n\np2", "p1\n\np2"),  # long blank runs shrink to one blank line
        ("p1\n\np2\np3", "p1\n\np2\np3"),  # paragraph structure is kept
        ("e\u0301", "\u00e9"),  # NFD becomes NFC
        ("", ""),
        ("   \n \t ", ""),
    ],
)
def test_normalize_document_text(raw: str, expected: str) -> None:
    assert normalize_document_text(raw) == expected


def test_normalisation_keeps_visible_punctuation_and_quotes() -> None:
    text = "He said, \u201cWe acted \u2014 decisively.\u201d Price: \u20ac4.1 (up 25%)."
    assert normalize_document_text(text) == text


@given(st.text(max_size=300))
def test_normalisation_is_idempotent(text: str) -> None:
    once = normalize_document_text(text)
    assert normalize_document_text(once) == once


@given(st.text(max_size=300))
def test_normalised_text_has_no_hazardous_characters(text: str) -> None:
    result = normalize_document_text(text)
    assert unicodedata.normalize("NFC", result) == result
    assert "\r" not in result and "\t" not in result and "\n\n\n" not in result
    assert result == result.strip()
    for line in result.split("\n"):
        assert line == line.strip()
    for char in result:
        assert char not in "\u200b\u200e\u202e\ufeff\u00ad\u00a0\x00\x0b\x0c\u2028"


def test_sha256_hex_known_vector_and_text_equals_utf8_bytes() -> None:
    assert sha256_hex("abc") == "ba7816bf8f01cfea414140de5dae2223b00361a396177a9cb410ff61f20015ad"
    assert sha256_hex("caf\u00e9") == sha256_hex("caf\u00e9".encode())
    assert sha256_hex(b"") == "e3b0c44298fc1c149afbf4c8996fb92427ae41e4649b934ca495991b7852b855"


def test_clean_text_lives_in_core_and_is_unchanged() -> None:
    assert clean_text("  a\u200b \n b ", 50) == "a b"
