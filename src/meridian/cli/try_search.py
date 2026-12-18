"""Try a search provider by hand.

    python -m meridian.cli.try_search "northern reserve bank rate rise"
        Queries the SearXNG instance in config/tools.yaml (default http://localhost:8080) and
        prints the cleaned results: unsafe URLs, duplicates and tracking parameters are already
        removed; what was dropped and why is listed at the end.

    python -m meridian.cli.try_search "query" --record evaluation/search_cache/run1.jsonl
        Also appends the response to a JSON Lines file (with the capture date). Replay it later,
        offline, with --provider fixture --fixture evaluation/search_cache/run1.jsonl.

Your SearXNG instance must allow JSON output (settings.yml: search.formats: [html, json]).
"""

from __future__ import annotations

import argparse
import asyncio
import sys
from collections.abc import Sequence
from datetime import date
from pathlib import Path
from typing import Any, TextIO

from pydantic import ValidationError

from meridian.core import load_dotenv
from meridian.core.clock import Clock
from meridian.core.errors import ConfigError
from meridian.tools.search import (
    RecordingProvider,
    SearchConfig,
    SearchError,
    SearchProvider,
    SearchQuery,
    build_provider,
    load_search_config,
)

DEFAULT_CONFIG = Path("config/tools.yaml")


def _print(out: TextIO, text: str = "") -> None:
    out.write(text + "\n")


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="try_search", description=__doc__.split("\n\n")[0])
    parser.add_argument("query")
    parser.add_argument("--config", default=str(DEFAULT_CONFIG))
    parser.add_argument("--provider", choices=["searxng", "tavily", "fixture"], default=None)
    parser.add_argument(
        "--tavily-topic",
        choices=["general", "news"],
        default=None,
        help="Tavily only: 'news' returns publication dates (needed for date cut-offs)",
    )
    parser.add_argument(
        "--base-url", default=None, help="SearXNG address, e.g. http://localhost:8080"
    )
    parser.add_argument("--fixture", default=None, help="recorded responses to replay (JSON Lines)")
    parser.add_argument(
        "--record", default=None, help="append the response to this JSON Lines file"
    )
    parser.add_argument("--max-results", type=int, default=10)
    parser.add_argument("--page", type=int, default=1)
    parser.add_argument("--language", default=None, help="e.g. en, hi")
    parser.add_argument("--time-range", choices=["day", "month", "year"], default=None)
    parser.add_argument("--date-to", default=None, help="drop results published after YYYY-MM-DD")
    parser.add_argument(
        "--exclude-fact-check", action="store_true", help="drop fact-checking sites"
    )
    return parser


def _config(args: argparse.Namespace) -> SearchConfig:
    path = Path(args.config)
    base = load_search_config(path) if path.exists() else SearchConfig()
    updates: dict[str, Any] = {}
    if args.provider:
        updates["provider"] = args.provider
    if args.base_url:
        updates["base_url"] = args.base_url
    if args.fixture:
        updates["fixture_path"] = args.fixture
        updates.setdefault("provider", "fixture")
    if args.tavily_topic:
        updates["tavily_topic"] = args.tavily_topic
    if args.exclude_fact_check:
        updates["exclude_fact_check"] = True
    try:
        return SearchConfig.model_validate({**base.model_dump(), **updates})
    except ValidationError as exc:
        raise ConfigError(f"invalid option: {exc}") from exc


async def _run(
    args: argparse.Namespace, config: SearchConfig, out: TextIO, transport: Any, clock: Clock | None
) -> int:
    kwargs: dict[str, Any] = {}
    if transport is not None:
        kwargs["transport"] = transport
    if clock is not None:
        kwargs["clock"] = clock
    provider: SearchProvider = build_provider(config, **kwargs)
    if args.record:
        provider = RecordingProvider(provider, args.record, clock)
    try:
        query = SearchQuery(
            text=args.query,
            max_results=args.max_results,
            page=args.page,
            language=args.language,
            time_range=args.time_range,
            date_to=date.fromisoformat(args.date_to) if args.date_to else None,
        )
    except (ValidationError, ValueError) as exc:
        _print(out, f"Invalid search options: {exc}")
        return 2
    try:
        response = await provider.search(query)
    except SearchError as exc:
        _print(out, f"Search failed: {exc.code}")
        _print(out, f"  {exc.detail}")
        _print(out, f"  retryable: {exc.retryable}")
        return 1
    finally:
        close = getattr(provider, "aclose", None) or getattr(
            getattr(provider, "_inner", None), "aclose", None
        )
        if close is not None:
            await close()
    _print(out, f"Provider: {response.provider}   Query: {response.query.text!r}")
    total = f" (engine reports about {response.total_reported})" if response.total_reported else ""
    _print(
        out,
        f"Results: {len(response.hits)}{total}   Retrieved: {response.retrieved_at.isoformat()}",
    )
    for hit in response.hits:
        _print(out)
        _print(out, f"{hit.rank:>2}. [{hit.domain}] {hit.title}")
        _print(out, f"    {hit.url}")
        when = hit.published_at.date().isoformat() if hit.published_at else "unknown"
        _print(out, f"    published: {when}   engines: {', '.join(hit.engines) or '-'}")
        if hit.snippet:
            _print(out, f"    {hit.snippet[:200]}")
    if response.dropped:
        _print(out)
        _print(
            out, "Dropped: " + ", ".join(f"{k}={v}" for k, v in sorted(response.dropped.items()))
        )
    for warning in response.warnings:
        _print(out, f"Warning: {warning}")
    if args.record:
        _print(out, f"Recorded to {args.record}")
    return 0


def main(
    argv: Sequence[str] | None = None,
    *,
    out: TextIO | None = None,
    transport: Any = None,
    clock: Clock | None = None,
) -> int:
    load_dotenv()  # keys from a .env file, if there is one
    out = out or sys.stdout
    args = build_parser().parse_args(argv)
    try:
        config = _config(args)
    except ConfigError as exc:
        _print(out, f"Configuration problem: {exc}")
        return 2
    try:
        return asyncio.run(_run(args, config, out, transport, clock))
    except SearchError as exc:  # factory errors (for example a missing fixture file)
        _print(out, f"Search failed: {exc.code}")
        _print(out, f"  {exc.detail}")
        return 1


if __name__ == "__main__":  # pragma: no cover
    raise SystemExit(main())
