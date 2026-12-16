"""Choosing which search results to read, by code (never by a model)."""

from __future__ import annotations

import re
from collections import Counter
from collections.abc import Collection, Iterable
from urllib.parse import urlsplit

from meridian.agents.a04_research.ports import SearchItem
from meridian.schemas import SourceType

# Pages that are mostly video, feeds or logins: extraction is poor and the text is not an article.
DEFAULT_SKIP_DOMAINS = (
    "tavily.com",  # the search provider's own pages, not reporting
    "youtube.com", "youtu.be", "facebook.com", "instagram.com", "tiktok.com", "x.com",
    "twitter.com", "reddit.com", "t.me", "linkedin.com",
)  # fmt: skip
FACT_CHECK_DOMAINS = (
    "snopes.com", "politifact.com", "factcheck.org", "fullfact.org", "factcheck.afp.com",
    "altnews.in", "boomlive.in",
)  # fmt: skip
_OFFICIAL_SUFFIXES = (".gov", ".mil", ".int", ".nic.in", ".europa.eu", ".gc.ca")


def domain_of(url: str) -> str:
    """Lower-case host without a leading ``www.``/``m.``/``amp.`` ('' when unusable)."""
    host = (urlsplit(url).hostname or "").lower().rstrip(".")
    for prefix in ("www.", "m.", "amp."):
        if host.startswith(prefix):
            host = host[len(prefix) :]
    return host


def _matches(domain: str, names: Iterable[str]) -> bool:
    return any(domain == n or domain.endswith("." + n) for n in names)


def _is_official(domain: str) -> bool:
    return (
        any(domain.endswith(s) for s in _OFFICIAL_SUFFIXES)
        or ".gov." in domain
        or domain.startswith("gov.")
        or domain == "canada.ca"  # the Government of Canada
    )


def classify_source(domain: str) -> SourceType:
    """A cautious guess from the host name only: official sites and fact-checkers are recognised,
    everything else is a secondary source. The model can never raise this."""
    if _matches(domain, FACT_CHECK_DOMAINS):
        return SourceType.FACT_CHECK
    if _is_official(domain):
        return SourceType.PRIMARY_OFFICIAL
    return SourceType.SECONDARY


def _normal(url: str) -> str:
    parts = urlsplit(url)
    host = (parts.hostname or "").lower()
    return f"{parts.scheme.lower()}://{host}{parts.path.rstrip('/')}?{parts.query}"


def select_urls(
    items: Iterable[SearchItem],
    *,
    seen_urls: Collection[str],
    domain_counts: Counter[str],
    max_per_domain: int,
    limit: int,
    skip_domains: Collection[str] = DEFAULT_SKIP_DOMAINS,
    exclude_fact_check: bool = False,
) -> tuple[list[SearchItem], Counter[str]]:
    """The first ``limit`` results, in rank order, that are new, not skipped and within the
    per-domain cap. Returns the chosen items and what was left out and why (for the report)."""
    chosen: list[SearchItem] = []
    left_out: Counter[str] = Counter()
    seen = {_normal(u) for u in seen_urls}
    planned: Counter[str] = Counter()
    for item in items:
        domain = domain_of(item.url)
        key = _normal(item.url)
        if not domain:
            left_out["bad_url"] += 1
        elif key in seen:
            left_out["already_seen"] += 1
        elif _matches(domain, skip_domains):
            left_out["skipped_domain"] += 1
        elif exclude_fact_check and _matches(domain, FACT_CHECK_DOMAINS):
            left_out["fact_check_excluded"] += 1
        elif domain_counts[domain] + planned[domain] >= max_per_domain:
            left_out["domain_cap"] += 1
        elif len(chosen) >= limit:
            left_out["over_limit"] += 1
        else:
            chosen.append(item)
            planned[domain] += 1
            seen.add(key)
    return chosen, left_out


_CAPITALISED = re.compile(r"\b[A-Z][\w\u2019'-]{2,}")
_NOT_A_NAME = frozenset(
    (
        "the this that these those after before many some all its his her their monday tuesday "
        + "wednesday thursday friday saturday sunday january february march april may june july "
        + "august september october november december"
    ).split()
)


# capitalised words that many different subjects share
_GENERIC = frozenset(
    (
        "president prime minister government parliament court supreme high bank reserve central "
        + "federal national state states united republic union ministry university institute "
        + "council committee commission party police army world cup final league team tower "
        + "city new north south east west general company group international"
    ).split()
)


def _names(claim_text: str) -> set[str]:
    """Capitalised words that are probably names.

    The first word of a sentence is capitalised anyway, so it counts only if the next word is
    capitalised too ("Gadi Vale ..."). This errs towards filtering nothing."""
    words = claim_text.split()
    if len(words) > 1 and not words[1][:1].isupper():
        words = words[1:]
    found = _CAPITALISED.findall(" ".join(words))
    return {w.removesuffix("\u2019s").removesuffix("'s").lower() for w in found} - _NOT_A_NAME


def off_topic(claim_text: str, page_text: str) -> bool:
    """True if the page mentions none of the distinctive names in the claim.

    A cheap filter for search results about something else: for "The Zorvath Reserve Bank" a page
    must say "Zorvath", not merely "Reserve". A claim made only of common capitalised words falls
    back to those, a claim without names filters nothing, and one mention keeps the page."""
    every = _names(claim_text)
    names = (every - _GENERIC) or every
    page = page_text.lower()
    return bool(names) and not any(re.search(rf"\b{re.escape(n)}", page) for n in names)
