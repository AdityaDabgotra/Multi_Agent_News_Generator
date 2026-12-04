"""robots.txt parsing and matching (RFC 9309), including the wildcards the stdlib parser lacks."""

import time

import pytest
from hypothesis import given
from hypothesis import strategies as st

from meridian.tools.fetch_gateway.robots import ALLOW_ALL, DISALLOW_ALL, MAX_RULES, parse_robots

TOKEN = "MeridianBot"


def allowed(robots: str, path: str, token: str = TOKEN) -> bool:
    return parse_robots(robots, token).allowed(path)


def test_empty_and_missing_rules_allow_everything() -> None:
    assert allowed("", "/anything")
    assert allowed("User-agent: *\nDisallow:\n", "/anything")  # empty Disallow = allow all
    assert allowed("Sitemap: https://example.com/s.xml\n", "/x")  # no group at all
    assert ALLOW_ALL.allowed("/x") and not DISALLOW_ALL.allowed("/x")


def test_simple_disallow_is_a_prefix_match() -> None:
    robots = "User-agent: *\nDisallow: /private\n"
    assert not allowed(robots, "/private")
    assert not allowed(robots, "/private/page")
    assert not allowed(robots, "/private-area")  # prefix, not directory
    assert allowed(robots, "/public")
    assert not allowed("User-agent: *\nDisallow: /\n", "/anything")


def test_query_strings_are_part_of_the_match() -> None:
    robots = "User-agent: *\nDisallow: /search?q=\n"
    assert not allowed(robots, "/search?q=cats")
    assert allowed(robots, "/search")


@pytest.mark.parametrize(
    ("pattern", "path", "expected"),
    [
        ("/*.pdf", "/a/b/report.pdf", False),
        ("/*.pdf", "/a/b/report.pdf?x=1", False),  # no $, so the rest may follow
        ("/*.pdf$", "/a/b/report.pdf", False),
        ("/*.pdf$", "/a/b/report.pdf?x=1", True),  # $ anchors the end
        ("/*.pdf$", "/a/report.html", True),
        ("/a/*/c", "/a/b/c", False),
        ("/a/*/c", "/a/c", True),
        ("/*", "/anything", False),
        ("/fish*", "/fish", False),
        ("/*?session=", "/page?session=1", False),
        ("/*/private/*/data", "/x/private/y/data", False),
        ("/*/private/*/data", "/x/private/y/info", True),
        ("/a$", "/a", False),
        ("/a$", "/ab", True),
    ],
)
def test_wildcards_and_end_anchor(pattern: str, path: str, expected: bool) -> None:
    assert allowed(f"User-agent: *\nDisallow: {pattern}\n", path) is expected


def test_longest_match_wins_and_allow_wins_a_tie() -> None:
    robots = "User-agent: *\nDisallow: /docs\nAllow: /docs/public\n"
    assert allowed(robots, "/docs/public/x")
    assert not allowed(robots, "/docs/secret")
    tie = "User-agent: *\nDisallow: /page\nAllow: /page\n"
    assert allowed(tie, "/page")
    assert not allowed("User-agent: *\nAllow: /a\nDisallow: /abc\n", "/abc")  # longer Disallow wins


def test_most_specific_user_agent_group_is_used_instead_of_star() -> None:
    robots = "User-agent: *\nDisallow: /\n\nUser-agent: MeridianBot\nDisallow: /private\n"
    assert allowed(robots, "/public")  # our own group, not the blanket block
    assert not allowed(robots, "/private")
    assert not allowed(robots, "/public", token="OtherBot")  # falls back to *


@pytest.mark.parametrize(
    "agent_line", ["meridianbot", "MERIDIANBOT", "MeridianBot/1.2", "  MeridianBot  "]
)
def test_agent_matching_ignores_case_whitespace_and_version(agent_line: str) -> None:
    assert not allowed(f"User-agent: {agent_line}\nDisallow: /\n", "/x")


def test_consecutive_user_agent_lines_share_one_group() -> None:
    robots = "User-agent: BotA\nUser-agent: MeridianBot\nDisallow: /shared\n"
    assert not allowed(robots, "/shared")
    assert allowed(robots, "/other")


def test_a_user_agent_line_after_rules_starts_a_new_group() -> None:
    robots = "User-agent: BotA\nDisallow: /a\nUser-agent: MeridianBot\nDisallow: /b\n"
    assert allowed(robots, "/a") and not allowed(robots, "/b")


def test_groups_for_the_same_agent_are_merged() -> None:
    robots = "User-agent: MeridianBot\nDisallow: /a\n\nUser-agent: MeridianBot\nDisallow: /b\n"
    assert not allowed(robots, "/a") and not allowed(robots, "/b")


def test_comments_blank_lines_bom_and_unknown_lines_are_tolerated() -> None:
    robots = (
        "\ufeff# comment\n\nUser-agent: *  # everyone\nDisallow: /x # no\nHost: example.com\n"
        "garbage line without colon\nSitemap: https://e.com/s.xml\n"
    )
    assert not allowed(robots, "/x") and allowed(robots, "/y")


def test_field_names_are_case_insensitive() -> None:
    assert not allowed("USER-AGENT: *\nDISALLOW: /x\n", "/x")


def test_percent_escapes_compare_case_insensitively() -> None:
    assert not allowed("User-agent: *\nDisallow: /caf%c3%a9\n", "/caf%C3%A9")


def test_crawl_delay_is_parsed_per_group() -> None:
    robots = "User-agent: *\nCrawl-delay: 2\n\nUser-agent: MeridianBot\nCrawl-delay: 7.5\n"
    assert parse_robots(robots, TOKEN).crawl_delay == 7.5
    assert parse_robots(robots, "Other").crawl_delay == 2
    assert parse_robots("User-agent: *\nCrawl-delay: soon\n", TOKEN).crawl_delay is None
    assert parse_robots("User-agent: *\nCrawl-delay: -3\n", TOKEN).crawl_delay is None
    assert parse_robots("User-agent: *\nDisallow: /x\n", TOKEN).crawl_delay is None


def test_rules_before_any_user_agent_are_ignored() -> None:
    assert allowed("Disallow: /\nUser-agent: Other\nDisallow: /y\n", "/x")


def test_pathological_wildcard_patterns_are_fast() -> None:
    """No regular expressions: a classic catastrophic-backtracking pattern stays linear-ish."""
    robots = "User-agent: *\nDisallow: /" + "*a" * 200 + "*b\n"
    started = time.perf_counter()
    assert allowed(robots, "/" + "a" * 4000)
    assert time.perf_counter() - started < 2.0


def test_rule_count_is_capped() -> None:
    lines = "".join(f"Disallow: /p{i}\n" for i in range(MAX_RULES + 50))
    rules = parse_robots("User-agent: *\n" + lines, TOKEN)
    assert len(rules.rules) == MAX_RULES
    assert not rules.allowed("/p0") and not rules.allowed(f"/p{MAX_RULES - 1}")
    assert rules.allowed("/unlisted")


@given(st.text(max_size=400), st.text(max_size=80))
def test_never_raises_on_arbitrary_text(text: str, path: str) -> None:
    assert isinstance(parse_robots(text, TOKEN).allowed(path), bool)


@given(
    st.text(alphabet="/*$abc?%0123456789", max_size=30), st.text(alphabet="/abc?%01", max_size=30)
)
def test_a_lone_star_group_with_arbitrary_pattern_never_raises(pattern: str, path: str) -> None:
    parse_robots(f"User-agent: *\nDisallow: {pattern}\nAllow: {pattern}\n", TOKEN).allowed(path)
