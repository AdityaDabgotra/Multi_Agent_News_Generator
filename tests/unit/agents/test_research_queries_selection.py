# ruff: noqa: E501
"""Query building, URL selection and source classification for the research loop (pure)."""

from collections import Counter

import pytest

from meridian.agents.a04_research import (
    SearchItem,
    build_queries,
    classify_source,
    domain_of,
    keywords,
    select_urls,
)
from meridian.schemas import SourceType

CLAIM = "The Northern Reserve Bank raised its benchmark rate by 25 basis points on Tuesday."


def test_keywords_are_content_words_and_numbers_in_order_without_repeats() -> None:
    assert keywords(CLAIM) == [
        "Northern",
        "Reserve",
        "Bank",
        "raised",
        "benchmark",
        "rate",
        "25",
        "basis",
    ]
    assert keywords("It was 25 and 25 again, 2026 rates.") == ["25", "again", "2026", "rates"]
    assert keywords("a an of to") == []


def test_keywords_are_capped() -> None:
    assert len(keywords(" ".join(f"word{i}abc" for i in range(30)))) == 8


def test_queries_start_with_the_claim_then_keywords_then_steered_variants() -> None:
    queries = build_queries(CLAIM, 5)
    assert queries[0] == CLAIM.rstrip() and queries[1].startswith("Northern Reserve Bank")
    assert queries[2].endswith("official statement") and queries[3].endswith("denied")
    assert len(queries) == 5 and len({q.lower() for q in queries}) == 5


def test_the_number_of_queries_is_respected_and_short_claims_do_not_repeat() -> None:
    assert len(build_queries(CLAIM, 2)) == 2
    assert build_queries("rates", 1) == ["rates"]
    assert len(build_queries("rates rise", 5)) <= 5
    with pytest.raises(ValueError):
        build_queries(CLAIM, 0)


def test_a_very_long_claim_gives_a_clipped_first_query() -> None:
    long_claim = " ".join(["alpha"] * 200)
    assert len(build_queries(long_claim, 1)[0]) <= 250


def item(url: str) -> SearchItem:
    return SearchItem(url=url, title="t", snippet="s")


def test_selection_keeps_rank_order_and_drops_seen_and_capped_domains() -> None:
    items = [
        item("https://a.com/1"),
        item("https://a.com/2"),
        item("https://www.b.com/x"),
        item("https://b.com/y"),
        item("https://c.com/z"),
    ]
    chosen, left_out = select_urls(
        items, seen_urls=set(), domain_counts=Counter(), max_per_domain=1, limit=10
    )
    assert [i.url for i in chosen] == ["https://a.com/1", "https://www.b.com/x", "https://c.com/z"]
    assert left_out == {"domain_cap": 2}


def test_selection_respects_pages_already_read_and_the_limit() -> None:
    items = [
        item("https://a.com/1"),
        item("https://b.com/1"),
        item("https://c.com/1"),
        item("https://d.com/1"),
    ]
    chosen, left_out = select_urls(
        items,
        seen_urls={"https://a.com/1/"},
        domain_counts=Counter({"b.com": 1}),
        max_per_domain=1,
        limit=1,
    )
    assert [i.url for i in chosen] == ["https://c.com/1"]
    assert left_out == {"already_seen": 1, "domain_cap": 1, "over_limit": 1}


def test_social_and_video_domains_and_optionally_fact_checkers_are_skipped() -> None:
    items = [
        item("https://www.youtube.com/watch?v=1"),
        item("https://m.facebook.com/p"),
        item("https://snopes.com/x"),
        item("https://news.example/a"),
    ]
    chosen, left_out = select_urls(
        items, seen_urls=set(), domain_counts=Counter(), max_per_domain=1, limit=5
    )
    assert [i.url for i in chosen] == ["https://snopes.com/x", "https://news.example/a"]
    assert left_out == {"skipped_domain": 2}
    chosen, left_out = select_urls(
        items,
        seen_urls=set(),
        domain_counts=Counter(),
        max_per_domain=1,
        limit=5,
        exclude_fact_check=True,
    )
    assert [i.url for i in chosen] == ["https://news.example/a"] and left_out[
        "fact_check_excluded"
    ] == 1


def test_urls_with_different_queries_are_different_pages() -> None:
    items = [item("https://a.com/p?id=1"), item("https://a.com/p?id=2")]
    chosen, _ = select_urls(
        items, seen_urls=set(), domain_counts=Counter(), max_per_domain=2, limit=5
    )
    assert len(chosen) == 2


def test_unusable_urls_are_dropped() -> None:
    chosen, left_out = select_urls(
        [item("not a url")], seen_urls=set(), domain_counts=Counter(), max_per_domain=1, limit=5
    )
    assert chosen == [] and left_out == {"bad_url": 1}


@pytest.mark.parametrize(
    ("url", "domain"),
    [
        ("https://www.Example.com/a", "example.com"),
        ("https://m.site.org/x", "site.org"),
        ("https://amp.site.org/", "site.org"),
        ("https://news.bbc.co.uk/x", "news.bbc.co.uk"),
        ("garbage", ""),
    ],
)
def test_domain_of(url: str, domain: str) -> None:
    assert domain_of(url) == domain


@pytest.mark.parametrize(
    ("domain", "expected"),
    [
        ("pib.gov.in", SourceType.PRIMARY_OFFICIAL), ("whitehouse.gov", SourceType.PRIMARY_OFFICIAL),
        ("rbi.org.in", SourceType.SECONDARY), ("data.gov.uk", SourceType.PRIMARY_OFFICIAL),
        ("ec.europa.eu", SourceType.PRIMARY_OFFICIAL), ("un.int", SourceType.PRIMARY_OFFICIAL),
        ("gov.uk", SourceType.PRIMARY_OFFICIAL), ("snopes.com", SourceType.FACT_CHECK), ("www.politifact.com", SourceType.FACT_CHECK),
        ("bbc.com", SourceType.SECONDARY), ("fakegov.com", SourceType.SECONDARY), ("", SourceType.SECONDARY),
    ],
)  # fmt: skip
def test_source_classification_is_cautious(domain: str, expected: SourceType) -> None:
    assert classify_source(domain) is expected
