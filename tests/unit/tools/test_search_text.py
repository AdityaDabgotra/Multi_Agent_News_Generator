"""Cleaning of untrusted search text and URLs."""

import pytest
from hypothesis import given, settings
from hypothesis import strategies as st

from meridian.security import UrlBlocked, validate_url
from meridian.tools.search import canonicalize_url, clean_text, dedupe_key, sanitize_query
from meridian.tools.search.text import domain_of


def test_clean_text_removes_control_bidi_and_zero_width_characters() -> None:
    dirty = "Rates\u0000 rise\u202e\u200b now\ufeff\x07 \u2028ok"
    assert clean_text(dirty, 100) == "Rates rise now ok"


def test_clean_text_collapses_whitespace_and_normalises_unicode() -> None:
    assert clean_text("  a \n\t b   c  ", 50) == "a b c"
    assert clean_text("cafe\u0301", 50) == "caf\u00e9"  # NFC


def test_clean_text_truncates_with_an_ellipsis_within_the_limit() -> None:
    result = clean_text("word " * 100, 20)
    assert len(result) <= 20 and result.endswith("\u2026")
    assert clean_text("short", 20) == "short"


@pytest.mark.parametrize("value", [None, 5, 3.2, ["a"], {"a": 1}, b"bytes", True])
def test_clean_text_returns_empty_for_non_strings(value: object) -> None:
    assert clean_text(value, 50) == ""


@pytest.mark.parametrize(
    ("query", "expected"),
    [
        ("northern reserve bank rate", "northern reserve bank rate"),
        ("!images cats", "images cats"),  # bang removed
        ("!!w einstein", "w einstein"),  # external-redirect bang removed
        (":fr bonjour", "fr bonjour"),  # language shortcut removed
        ("a !b :c !!d e", "a b c d e"),
        ("  spaced \n out\t", "spaced out"),
        ("rate\u0000\u202e rise", "rate rise"),
        ("price is 5! really", "price is 5! really"),  # a bang INSIDE a word is harmless
    ],
)
def test_sanitize_query_neutralises_engine_operators(query: str, expected: str) -> None:
    assert sanitize_query(query) == expected


def test_sanitize_query_can_become_empty() -> None:
    assert sanitize_query("!!! ::: !") == ""


@given(st.text(max_size=200))
def test_sanitized_queries_never_contain_word_leading_operators(query: str) -> None:
    for word in sanitize_query(query).split():
        assert not word.startswith(("!", ":"))


@pytest.mark.parametrize(
    ("url", "expected"),
    [
        ("https://example.com/a?id=7&utm_source=x&utm_medium=y", "https://example.com/a?id=7"),
        ("https://example.com/a?fbclid=abc", "https://example.com/a"),
        ("https://example.com/a?gclid=1&q=cats&msclkid=2", "https://example.com/a?q=cats"),
        ("https://example.com/a?id=7&b=2", "https://example.com/a?id=7&b=2"),
        (
            "https://example.com/a?q=a%20b",
            "https://example.com/a?q=a%20b",
        ),  # untouched when nothing stripped
        ("https://example.com/a?UTM_Source=x&keep=1", "https://example.com/a?keep=1"),
        ("https://example.com/a#section", "https://example.com/a"),
        ("HTTPS://Example.COM./a", "https://example.com/a"),
        ("https://example.com/a?flag&utm_x=1", "https://example.com/a?flag="),
    ],
)
def test_canonicalize_strips_tracking_but_keeps_real_parameters(url: str, expected: str) -> None:
    assert canonicalize_url(url) == expected


@pytest.mark.parametrize(
    "url",
    [
        "http://127.0.0.1/", "http://169.254.169.254/latest/meta-data/", "http://[::1]/",
        "http://2130706433/", "http://localhost/", "javascript:alert(1)", "file:///etc/passwd",
        "https://user:pw@example.com/", "https://example.com:8080/", "ftp://example.com/",
        "", "   ", "https://exa mple.com/", "https://example.com/\r\nX: y",
    ],
)  # fmt: skip
def test_result_urls_that_fail_the_ssrf_policy_are_rejected(url: str) -> None:
    assert canonicalize_url(url) is None


@pytest.mark.parametrize(
    "pair",
    [
        ("http://example.com/a", "https://www.example.com/a/"),
        ("https://EXAMPLE.com/a", "https://example.com/a"),
        ("https://example.com", "https://example.com/"),
    ],
)
def test_dedupe_key_ignores_scheme_www_case_and_trailing_slash(pair: tuple[str, str]) -> None:
    assert dedupe_key(pair[0]) == dedupe_key(pair[1])


@pytest.mark.parametrize(
    "pair",
    [
        ("https://example.com/a", "https://example.com/b"),
        ("https://example.com/a?id=1", "https://example.com/a?id=2"),
        ("https://example.com/a", "https://other.example.com/a"),
    ],
)
def test_dedupe_key_distinguishes_different_pages(pair: tuple[str, str]) -> None:
    assert dedupe_key(pair[0]) != dedupe_key(pair[1])


def test_domain_of_drops_www_and_port_and_case() -> None:
    assert domain_of("https://www.News.Example.com:443/x") == "news.example.com"


@settings(max_examples=300)
@given(st.text(max_size=100))
def test_canonicalize_is_total_idempotent_and_safe(text: str) -> None:
    result = canonicalize_url("https://" + text)
    if result is None:
        return
    validate_url(result)  # an accepted URL always passes the static policy again
    assert canonicalize_url(result) == result
    assert "#" not in result


@settings(max_examples=200)
@given(st.text(max_size=80))
def test_canonicalize_never_raises_on_arbitrary_text(text: str) -> None:
    try:
        canonicalize_url(text)
    except UrlBlocked:  # pragma: no cover - must not escape
        pytest.fail("UrlBlocked escaped canonicalize_url")
