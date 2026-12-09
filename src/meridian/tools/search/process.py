"""Turn raw engine results into cleaned, validated, de-duplicated, leakage-filtered hits."""

from __future__ import annotations

from collections import Counter
from dataclasses import dataclass, field
from datetime import UTC, date, datetime
from email.utils import parsedate_to_datetime
from typing import Literal

from meridian.security import UrlPolicy
from meridian.tools.search.text import (
    canonicalize_url,
    clean_text,
    dedupe_key,
    domain_of,
)
from meridian.tools.search.types import MAX_SNIPPET_CHARS, MAX_TITLE_CHARS, SearchHit

# Starter list of fact-checking organisations. Benchmarks such as AVeriTeC are built from their
# articles, so retrieving them for benchmark claims is label leakage (EVALUATION_AND_BENCHMARKING
# section 1.3). Extend it; it is not exhaustive.
FACT_CHECK_DOMAINS: tuple[str, ...] = (
    "snopes.com", "politifact.com", "factcheck.org", "fullfact.org", "leadstories.com",
    "checkyourfact.com", "africacheck.org", "factcheck.afp.com", "boomlive.in", "altnews.in",
    "factly.in", "newschecker.in", "vishvasnews.com", "factchecker.in",
)  # fmt: skip

UnknownDatePolicy = Literal["keep", "drop"]


@dataclass(frozen=True)
class RawHit:
    """A result exactly as an adapter extracted it (still untrusted)."""

    url: object
    title: object = None
    snippet: object = None
    engines: tuple[str, ...] = ()
    published: object = None  # ISO 8601 text or None
    score: object = None


@dataclass(frozen=True)
class ResultPolicy:
    blocked_domains: tuple[str, ...] = ()
    exclude_fact_check: bool = False
    max_per_domain: int | None = None
    unknown_date_policy: UnknownDatePolicy = "keep"
    date_to: date | None = None
    url_policy: UrlPolicy = field(default_factory=UrlPolicy)


@dataclass(frozen=True)
class Processed:
    hits: tuple[SearchHit, ...]
    dropped: dict[str, int]
    warnings: tuple[str, ...]


def parse_published(value: object) -> datetime | None:
    """ISO 8601 (with or without time zone, 'Z' allowed) or an RFC 2822 date such as
    ``Sun, 06 Dec 2026 12:00:00 GMT`` to aware UTC; None when unusable."""
    if not isinstance(value, str) or not value.strip():
        return None
    text = value.strip()
    try:
        parsed = datetime.fromisoformat(text)
    except ValueError:
        try:
            parsed = parsedate_to_datetime(text)
        except (TypeError, ValueError, IndexError, OverflowError):
            return None
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=UTC)
    return parsed.astimezone(UTC)


def _domain_matches(domain: str, listed: tuple[str, ...]) -> bool:
    return any(domain == d or domain.endswith("." + d) for d in (x.lower() for x in listed))


def process_hits(raw_hits: list[RawHit], max_results: int, policy: ResultPolicy) -> Processed:
    """Clean, validate, de-duplicate and filter; keeps engine order; ranks from 1."""
    dropped: Counter[str] = Counter()
    blocked = policy.blocked_domains + (FACT_CHECK_DOMAINS if policy.exclude_fact_check else ())
    seen: dict[str, int] = {}
    per_domain: Counter[str] = Counter()
    hits: list[SearchHit] = []
    unknown_dates = 0

    for raw in raw_hits:
        url = canonicalize_url(raw.url, policy.url_policy) if isinstance(raw.url, str) else None
        if url is None:
            dropped["unsafe_or_invalid_url"] += 1
            continue
        domain = domain_of(url)
        if blocked and _domain_matches(domain, blocked):
            dropped["blocked_domain"] += 1
            continue
        key = dedupe_key(url)
        if key in seen:
            existing = hits[seen[key]]
            merged = tuple(dict.fromkeys(existing.engines + tuple(raw.engines)))
            hits[seen[key]] = existing.model_copy(update={"engines": merged})
            dropped["duplicate"] += 1
            continue
        published = parse_published(raw.published)
        if published is None:
            unknown_dates += 1
            if policy.date_to is not None and policy.unknown_date_policy == "drop":
                dropped["unknown_date"] += 1
                continue
        elif policy.date_to is not None and published.date() > policy.date_to:
            dropped["published_after_cutoff"] += 1
            continue
        if policy.max_per_domain is not None and per_domain[domain] >= policy.max_per_domain:
            dropped["domain_limit"] += 1
            continue
        title = clean_text(raw.title, MAX_TITLE_CHARS)
        snippet = clean_text(raw.snippet, MAX_SNIPPET_CHARS)
        score = (
            float(raw.score)
            if isinstance(raw.score, int | float) and not isinstance(raw.score, bool)
            else None
        )
        seen[key] = len(hits)
        per_domain[domain] += 1
        hits.append(
            SearchHit(
                rank=len(hits) + 1,
                url=url,
                title=title or domain,
                snippet=snippet,
                domain=domain,
                engines=tuple(raw.engines),
                published_at=published,
                score=score,
            )
        )

    warnings: list[str] = []
    if policy.date_to is not None and unknown_dates and policy.unknown_date_policy == "keep":
        warnings.append(
            f"{unknown_dates} result(s) have no publication date, so the cut-off "
            f"{policy.date_to.isoformat()} could not be checked for them (leakage risk)"
        )
    final = tuple(h.model_copy(update={"rank": i}) for i, h in enumerate(hits[:max_results], 1))
    cut = len(hits) - len(final)
    if cut:
        dropped["over_max_results"] += cut
    return Processed(final, dict(dropped), tuple(warnings))
