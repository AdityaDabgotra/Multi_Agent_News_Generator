# ruff: noqa: E501
"""Run every claim of a gold file through the whole verdict pipeline and score the labels.

    python -m meridian.cli.eval_verdicts --provider tavily
    python -m meridian.cli.eval_verdicts --report-only

Each claim takes minutes and search credits, so every result is written to ``--out`` as soon as it
is known. Running the same command again continues where it stopped (``--fresh`` starts over, and
is needed after a code or prompt change, otherwise old results are reported as if they were new).

Exit codes: 0 finished, 1 stopped early (search or model unavailable), 2 input or config.
"""

from __future__ import annotations

import argparse
import asyncio
import json
import sys
import time
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from datetime import date
from pathlib import Path
from typing import Any, TextIO

from meridian.agents.a04_research import FetchPort, ResearchAgent, ResearchInput, SearchPort
from meridian.cli.analyze_article import FATAL_STOPS, _context, _task
from meridian.cli.replay import ReplayCache, ReplayFetch, ReplaySearch
from meridian.cli.try_research import (
    ROLES,
    _load_policy,
    _print,
    add_challenge_arguments,
    challenge_rule,
    close_all,
    open_fetch,
    open_search,
    stop_reason_detail,
    verdict_for,
)
from meridian.core import SystemClock, load_dotenv, uuid7
from meridian.core.errors import ConfigError, PolicyError
from meridian.models import build_router, load_models_config
from meridian.prompting import PromptError
from meridian.schemas import Claim, ClaimType, Impact, Label
from meridian.synthesis.scoring import score, summarise
from meridian.tools.search import SearchError

TOPICS = ("news", "general")


@dataclass(frozen=True)
class GoldClaim:
    id: str
    claim: str
    expected: str
    claim_date: date | None = None
    date_to: date | None = None
    topic: str = "general"


def load_gold(path: Path) -> list[GoldClaim]:
    items: list[GoldClaim] = []
    seen: set[str] = set()
    for number, line in enumerate(path.read_text(encoding="utf-8-sig").splitlines(), start=1):
        if not line.strip():
            continue
        try:
            raw = json.loads(line)
            item = GoldClaim(
                id=str(raw["id"]),
                claim=str(raw["claim"]),
                expected=str(raw["expected"]),
                claim_date=date.fromisoformat(raw["claim_date"]) if raw.get("claim_date") else None,
                date_to=date.fromisoformat(raw["date_to"]) if raw.get("date_to") else None,
                topic=raw.get("topic", "general"),
            )
            score(item.expected, Label.UNVERIFIED)  # rejects an unknown kind of answer
            if not 10 <= len(item.claim) <= 600:
                raise ValueError("claim must be 10 to 600 characters")
            if item.topic not in TOPICS:
                raise ValueError(f"topic must be one of {', '.join(TOPICS)}")
            if item.id in seen:
                raise ValueError(f"id {item.id!r} is used twice")
        except (KeyError, TypeError, ValueError) as exc:
            raise ValueError(f"{path} line {number}: {exc}") from None
        seen.add(item.id)
        items.append(item)
    if not items:
        raise ValueError(f"{path} has no claims")
    return items


def load_results(path: Path) -> dict[str, dict[str, Any]]:
    """Results by id; the last line for an id wins. A half-written line is ignored."""
    results: dict[str, dict[str, Any]] = {}
    if not path.exists():
        return results
    for line in path.read_text(encoding="utf-8").splitlines():
        try:
            row = json.loads(line)
            Label(row["label"])
            results[row["id"]] = row
        except (ValueError, KeyError, TypeError):
            continue
    return results


def report(out: TextIO, gold: Sequence[GoldClaim], results: Mapping[str, dict[str, Any]]) -> None:
    done = [(g, results[g.id]) for g in gold if g.id in results]
    stale = [g.id for g, row in done if row.get("claim") != g.claim]
    done = [(g, row) for g, row in done if row.get("claim") == g.claim]
    _print(out, f"\n=== {len(done)} of {len(gold)} claims scored")
    if stale:
        _print(out, f"Claim text changed since it was run (use --fresh): {', '.join(stale)}")
    for g, row in done:
        label = Label(row["label"])
        _print(
            out,
            f"  {score(g.expected, label):9} {g.id}: expected {g.expected}, got {label.value} (rule {row['rule']}, origins {row['support']}/{row['refute']})",
        )
    if not done:
        return
    summary = summarise([(g.expected, Label(row["label"])) for g, row in done])
    _print(out, "  " + ", ".join(f"{name} {count}" for name, count in summary.counts.items()))
    _print(
        out,
        "  by kind (correct/total): "
        + ", ".join(
            f"{kind} {right}/{total}" for kind, (right, total) in summary.by_expected.items()
        ),
    )
    _print(
        out,
        "  opposite = the worst mistake. A few claims do not measure accuracy; thresholds stay uncalibrated.",
    )


def _build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(prog="eval_verdicts", description=__doc__.split("\n")[0])
    p.add_argument("--gold", default="eval/gold/verdicts_v1.jsonl")
    p.add_argument("--out", default="data/eval/verdicts.jsonl")
    p.add_argument("--ids", help="comma separated ids to run")
    p.add_argument("--limit", type=int, help="run at most this many new claims")
    p.add_argument("--fresh", action="store_true", help="forget earlier results in --out")
    p.add_argument("--report-only", action="store_true")
    p.add_argument("--provider", choices=["searxng", "tavily", "fixture"])
    p.add_argument("--max-rounds", type=int, default=3, choices=range(1, 6))
    p.add_argument("--max-pages", type=int, default=4, choices=range(1, 31))
    p.add_argument("--min-origins", type=int, default=3, choices=range(1, 11))
    p.add_argument("--max-llm-calls", type=int, default=100)
    p.add_argument("--store-dir")
    p.add_argument("--cache", help="folder that saves searches and pages and reuses them")
    p.add_argument("--no-robots", action="store_true")
    p.add_argument("--config", default="config/models.yaml")
    p.add_argument("--tools-config", default="config/tools.yaml")
    p.add_argument("--policy", default="config/verification_policy.yaml")
    add_challenge_arguments(p)
    return p


async def _run(
    args: argparse.Namespace,
    todo: Sequence[GoldClaim],
    bundle: Any,
    out: TextIO,
    search: SearchPort | None,
    fetch: FetchPort | None,
    environ: Mapping[str, str] | None,
    search_transport: Any,
) -> int:
    clock = SystemClock()
    closers: list[Any] = []
    searches: dict[str, SearchPort] = {}
    try:
        policy = _load_policy(args.policy)
        if fetch is None:
            fetch = await open_fetch(args, clock, closers)
        cache = ReplayCache(Path(args.cache)) if args.cache else None
        if cache:
            fetch = ReplayFetch(fetch, cache)
        target = Path(args.out)
        target.parent.mkdir(parents=True, exist_ok=True)
        for number, g in enumerate(todo, start=1):
            _print(out, f"[{number}/{len(todo)}] {g.id}: {g.claim}")
            port = search
            if port is None:
                if g.topic not in searches:
                    options = argparse.Namespace(**{**vars(args), "tavily_topic": g.topic})
                    searches[g.topic] = open_search(options, environ, search_transport, closers)
                port = searches[g.topic]
            if cache:
                port = ReplaySearch(port, cache, args.provider or "configured", g.topic)
            as_of = g.claim_date or clock.now().date()
            claim = Claim(
                claim_id=uuid7(), article_id=uuid7(), text=g.claim, original_span=(0, len(g.claim)),
                claim_type=ClaimType.EVENT, check_worthiness=1.0, verifiable=True, impact=Impact.LOW,
            )  # fmt: skip
            inp = ResearchInput(
                claim=claim, max_rounds=args.max_rounds, max_pages=args.max_pages,
                min_decisive_origins=args.min_origins, date_to=g.date_to,
                link_attribution=not args.no_attribution,
                challenge_rounds=args.challenge_rounds, challenge_pages=args.challenge_pages,
            )  # fmt: skip
            started = time.perf_counter()
            outcome = await ResearchAgent(
                port, fetch, challenge_rule(args.challenge, claim, policy, as_of)
            ).execute(
                _task("A04", ResearchAgent.agent_version, "research claim", args.max_llm_calls, clock.now()),
                inp,
                _context(bundle, args.max_llm_calls, clock),
            )  # fmt: skip
            output = outcome.output
            if output is None:
                err = outcome.result.error
                _print(out, f"  failed, not recorded: {err.message if err else 'unknown error'}")
                continue
            fatal = next(
                (r for r in (output.stop_reason, output.challenge_stop) if r in FATAL_STOPS), None
            )
            if fatal:
                _print(
                    out, f"  stopping: {fatal}. Nothing recorded for this claim; run again later."
                )
                detail = stop_reason_detail(output)
                if detail:
                    _print(out, f"  cause: {detail}")
                return 1
            result = verdict_for(claim, output, policy, as_of)
            row = {
                "id": g.id, "claim": g.claim, "label": result.label.value, "rule": result.rule_id,
                "support": output.supporting_origins, "refute": output.refuting_origins,
                "searches": output.searches, "seconds": round(time.perf_counter() - started),
                "stop": output.stop_reason,
                "queries": [
                    {"query": q.query, "results": q.results, "selected": q.selected,
                     "left_out": q.left_out, "error": q.error}
                    for q in output.queries
                ],
                "pages": [
                    {"url": d.url, "status": d.status, "detail": d.detail} for d in output.documents
                ],
                "evidence": [
                    {"stance": e.stance.value, "url": e.url, "quote": e.excerpt,
                     "why": output.judgements.get(str(e.evidence_id), [])}
                    for e in output.evidence
                ],
            }  # fmt: skip
            with target.open("a", encoding="utf-8") as handle:
                handle.write(json.dumps(row, ensure_ascii=False) + "\n")
            _print(
                out,
                f"  -> {result.label.value} ({score(g.expected, result.label)}), {row['seconds']}s",
            )
        if cache:
            _print(out, cache.summary())
        return 0
    except SearchError as exc:
        _print(out, f"Search problem: {exc.code}: {exc.detail}")
        return 2
    except (ValueError, ConfigError, PolicyError, PromptError) as exc:
        _print(out, f"Problem: {exc}")
        return 2
    finally:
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
    try:
        gold = load_gold(Path(args.gold))
    except (OSError, ValueError) as exc:
        _print(stream, f"Problem with the gold file: {exc}")
        return 2
    wanted = {i.strip() for i in args.ids.split(",")} if args.ids else None
    if wanted and (unknown := wanted - {g.id for g in gold}):
        _print(stream, f"Unknown ids: {', '.join(sorted(unknown))}")
        return 2
    target = Path(args.out)
    if args.fresh and not args.report_only:
        target.unlink(missing_ok=True)
    results = load_results(target)
    todo = [
        g for g in gold
        if (not wanted or g.id in wanted) and results.get(g.id, {}).get("claim") != g.claim
    ]  # fmt: skip
    if args.limit is not None:
        todo = todo[: max(args.limit, 0)]
    if args.report_only or not todo:
        report(stream, gold, results)
        return 0
    try:
        config = load_models_config(args.config)
        missing = [r for r in ROLES if r not in config.roles]
        if missing:
            raise ConfigError(f"roles missing in {args.config}: {', '.join(missing)}")
        bundle = build_router(config, environ=environ, transport=transport)
    except ConfigError as exc:
        _print(stream, f"Configuration problem: {exc}")
        return 2

    async def go() -> int:
        try:
            return await _run(args, todo, bundle, stream, search, fetch, environ, search_transport)
        finally:
            await bundle.aclose()

    code = asyncio.run(go())
    report(stream, gold, load_results(target))
    return code


if __name__ == "__main__":
    raise SystemExit(main())
