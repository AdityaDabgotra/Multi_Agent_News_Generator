# ruff: noqa: E501
"""Topic-to-News CLI: scan news on a topic, summarize, generate polished news, and pitch.

python -m meridian.cli.topic_news --topic "central bank rate decision" --provider tavily --tavily-topic news
"""

from __future__ import annotations

import argparse
import asyncio
import sys
from collections.abc import Mapping, Sequence
from pathlib import Path
from typing import Any, TextIO

from meridian.agents.a04_research import FetchPort, SearchPort
from meridian.agents.a18_pitcher import default_publishers, load_publishers
from meridian.cli.replay import ReplayCache, ReplayFetch, ReplaySearch
from meridian.cli.try_research import _print, close_all, open_fetch, open_search
from meridian.core import SystemClock, load_dotenv
from meridian.core.errors import ConfigError, MeridianError
from meridian.db import SqliteCaseStore
from meridian.models import build_router, load_models_config
from meridian.orchestration import (
    describe_sources,
    discover_topic_news,
    generate_and_polish_news,
    pitch_news_to_publishers,
    summarize_discovered_item,
)
from meridian.tools.search import SearchError


def _build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(prog="topic_news", description=(__doc__ or "").split("\n")[0])
    p.add_argument("--topic", required=True, help="topic to scan the web for")
    p.add_argument("--provider", choices=["searxng", "tavily", "fixture"])
    p.add_argument("--tavily-topic", choices=["general", "news"])
    p.add_argument("--max-pages", type=int, default=4, help="articles to discover (1 to 10)")
    p.add_argument("--discover-only", action="store_true", help="only discover and print articles")
    p.add_argument("--summarize", action="store_true", help="summarize each discovered article")
    p.add_argument(
        "--select", help="comma-separated 1-based article indices to synthesize (default: all)"
    )
    p.add_argument(
        "--genre",
        choices=["news", "profile", "commentary", "explainer", "verification_report"],
        default="news",
    )
    p.add_argument("--angle", default="", help="optional focus or angle for the generated article")
    p.add_argument("--pitch", help="comma-separated publisher IDs from --publishers-config")
    p.add_argument("--publishers-config", default="config/publishers.yaml")
    p.add_argument("--pitch-dir", default="data/pitches", help="folder to save pitch packets")
    p.add_argument("--editor-note", default="", help="optional note included in pitches")
    p.add_argument("--db", help="optional SQLite case store path")
    p.add_argument("--cache", help="replay cache directory")
    p.add_argument("--store-dir")
    p.add_argument("--no-robots", action="store_true")
    p.add_argument("--config", default="config/models.yaml")
    p.add_argument("--tools-config", default="config/tools.yaml")
    p.add_argument("--deterministic", action="store_true", help="use deterministic fallbacks only")
    return p


def _parse_indices(raw: str | None, total: int) -> list[int]:
    if not raw:
        return list(range(total))
    picked: list[int] = []
    for part in raw.split(","):
        part = part.strip()
        if not part:
            continue
        idx = int(part) - 1
        if not 0 <= idx < total:
            raise ValueError(f"selected index {part!r} out of range 1..{total}")
        if idx not in picked:
            picked.append(idx)
    if not picked:
        raise ValueError("no article indices selected")
    return picked


async def _run(
    args: argparse.Namespace,
    bundle: Any,
    out: TextIO,
    search: SearchPort | None,
    fetch: FetchPort | None,
    environ: Mapping[str, str] | None,
    search_transport: Any,
) -> int:
    clock = SystemClock()
    closers: list[Any] = []
    store = SqliteCaseStore(args.db, clock=clock) if args.db else None
    try:
        if search is None:
            search = open_search(args, environ, search_transport, closers)
        if fetch is None:
            fetch = await open_fetch(args, clock, closers)
        if args.cache:
            cache = ReplayCache(Path(args.cache))
            fetch = ReplayFetch(fetch, cache)
            search = ReplaySearch(
                search, cache, args.provider or "configured", args.tavily_topic or "general"
            )

        discovery = await discover_topic_news(
            args.topic,
            search=search,
            fetch=fetch,
            max_pages=args.max_pages,
            clock=clock,
        )
        if not discovery.items:
            _print(out, f"No news articles found for topic {args.topic!r}.")
            return 1

        items = list(discovery.items)
        if args.summarize:
            items = [
                await summarize_discovered_item(
                    item, bundle.router, deterministic_only=args.deterministic, clock=clock
                )
                for item in items
            ]

        _print(out, f"Discovered {len(items)} news article(s) for {discovery.topic!r}:")
        for n, item in enumerate(items, start=1):
            pub = item.published_at.date().isoformat() if item.published_at else "unknown date"
            _print(out, f"\n[{n}] {item.title}")
            _print(
                out,
                f"    Author: {item.author or 'Unknown'} | Published: {pub} | Source: {item.publisher}",
            )
            _print(out, f"    URL: {item.url}")
            if item.summary:
                _print(out, f"    Summary: {item.summary}")
            _print(out, f"    Full text ({len(item.full_text)} chars): {item.full_text[:280]}...")

        if args.discover_only:
            return 0

        chosen_indices = _parse_indices(args.select, len(items))
        selected = [items[i] for i in chosen_indices]
        package = await generate_and_polish_news(
            discovery.topic,
            selected,
            bundle.router,
            genre=args.genre,
            angle=args.angle,
            deterministic_only=args.deterministic,
            clock=clock,
            store=store,
        )
        ed = package.editorial
        if ed.refused or ed.gate is None:
            _print(out, f"\nNews generation refused: {ed.refusal_reason or 'unknown'}")
            return 1

        article = ed.gate.article
        _print(
            out,
            f"\n=== Final Polished Article ({article.genre}, status={article.status}, revisions={ed.revisions}) ===",
        )
        _print(out, f"Headline: {article.headline}\n")
        for s in article.sentences:
            _print(out, f"  {s.text}")
        _print(out, "\nClaim verdicts:")
        for entry in package.ledger:
            _print(out, f"  [{entry.verification.label.value}] {entry.claim.text}")
            for line in describe_sources(entry.claim, entry.evidence):
                _print(out, f"      - {line}")
        for warning in package.warnings:
            _print(out, f"  warning: {warning}")
        if article.unknowns:
            _print(out, "\nDisclosures / Unknowns:")
            for u in article.unknowns:
                _print(out, f"  - {u}")

        if args.pitch:
            pub_path = Path(args.publishers_config)
            catalog = load_publishers(pub_path) if pub_path.exists() else default_publishers()
            wanted_ids = [p.strip() for p in args.pitch.split(",") if p.strip()]
            targets = []
            for pid in wanted_ids:
                if pid not in catalog:
                    raise ConfigError(f"unknown publisher id {pid!r}")
                targets.append(catalog[pid])
            outcomes = await pitch_news_to_publishers(
                article,
                targets,
                bundle.router,
                editor_note=args.editor_note,
                source_urls=[i.url for i in selected],
                pitch_dir=args.pitch_dir,
                deterministic_only=args.deterministic,
                clock=clock,
                store=store,
            )
            _print(out, f"\n=== Pitches Prepared ({len(outcomes)}) ===")
            for o in outcomes:
                _print(
                    out,
                    f"  [{o.pitch.publisher_name}] {o.pitch.subject_line} ({o.status}: {o.packet_path or o.detail})",
                )
                _print(out, f"    Hook: {o.pitch.hook}")
        return 0
    except SearchError as exc:
        _print(out, f"Search problem: {exc.code}: {exc.detail}")
        return 2
    except (ValueError, MeridianError) as exc:
        _print(out, f"Problem: {exc}")
        return 2
    finally:
        if store is not None:
            store.close()
        await close_all(closers)


def main(
    argv: Sequence[str] | None = None,
    *,
    transport: Any | None = None,
    search_transport: Any | None = None,
    environ: Mapping[str, str] | None = None,
    out: TextIO | None = None,
    search: SearchPort | None = None,
    fetch: FetchPort | None = None,
) -> int:
    load_dotenv()  # keys from a .env file, if there is one
    stream = out if out is not None else sys.stdout
    if out is None and hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")
    args = _build_parser().parse_args(argv)
    if not 1 <= args.max_pages <= 10:
        _print(stream, "--max-pages must be 1 to 10.")
        return 2
    try:
        config = load_models_config(args.config)
        bundle = build_router(config, environ=environ, transport=transport)
    except ConfigError as exc:
        _print(stream, f"Configuration problem: {exc}")
        return 2

    async def go() -> int:
        try:
            return await _run(args, bundle, stream, search, fetch, environ, search_transport)
        finally:
            await bundle.aclose()

    return asyncio.run(go())


if __name__ == "__main__":
    raise SystemExit(main())
