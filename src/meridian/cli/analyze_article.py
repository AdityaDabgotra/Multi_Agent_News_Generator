# ruff: noqa: E501
"""Check the claims of one article: article -> claims -> research -> one verdict per claim.

    python -m meridian.cli.analyze_article --article story.txt --list-only
    python -m meridian.cli.analyze_article --url https://example.org/story --max-claims 3
        --provider tavily --tavily-topic news

The article comes from a UTF-8 text file (``--article``) or a web page read through the Fetch
Gateway (``--url``). A03 extracts the claims, code picks the most check-worthy verifiable ones, and
each runs through the research loop and the decision table. The article cannot confirm itself: its
own site is not searched (with ``--url`` or ``--source-url``), and pages that reuse its text are
not counted. There is deliberately no verdict for the article as a whole.

``--list-only`` stops after extraction: no search, no credits.

Exit codes: 0 finished, 1 the article could not be read, extracted or researched at all, 2 input or
config.
"""

from __future__ import annotations

import argparse
import asyncio
import sys
import time
from collections import Counter
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from datetime import UTC, date, datetime
from pathlib import Path
from typing import Any, TextIO

from meridian.agents import AgentContext
from meridian.agents.a02_planner import (
    PROMPTS_DIR as PLANNER_PROMPTS,
)
from meridian.agents.a02_planner import (
    InvestigationPlanInput,
    InvestigationPlannerAgent,
)
from meridian.agents.a03_claim_extractor import PROMPTS_DIR as EXTRACT_PROMPTS
from meridian.agents.a03_claim_extractor import ClaimExtractionInput, ClaimExtractorAgent
from meridian.agents.a04_reader import PROMPTS_DIR as READER_PROMPTS
from meridian.agents.a04_research import (
    FetchFailed,
    FetchPort,
    ResearchAgent,
    ResearchInput,
    SearchPort,
)
from meridian.agents.a04_research.selection import DEFAULT_SKIP_DOMAINS, domain_of
from meridian.agents.a05_evidence_analyst import PROMPTS_DIR as ANALYST_PROMPTS
from meridian.agents.a12_writer import LedgerEntry
from meridian.cli.replay import ReplayCache, ReplayFetch, ReplaySearch
from meridian.cli.report_html import CheckedClaim, Quote, render_report
from meridian.cli.try_research import (
    ROLES,
    _load_policy,
    _print,
    _print_verdict,
    _report,
    add_challenge_arguments,
    add_plan_and_profile_arguments,
    build_claim_plan,
    challenge_rule,
    close_all,
    open_fetch,
    open_search,
    research_line,
    resolve_budget_limits,
    time_line,
    verdict_for,
)
from meridian.core import BudgetGovernor, BudgetLimits, SystemClock, load_dotenv, uuid7
from meridian.core.errors import ConfigError, PolicyError
from meridian.db import SqliteCaseStore
from meridian.models import build_router, load_models_config
from meridian.orchestration import default_prompt_registry, run_editorial_pipeline
from meridian.prompting import PromptError, PromptRegistry
from meridian.schemas import AgentTask, BudgetSlice, Claim, Stance
from meridian.synthesis import select_claims
from meridian.tools.search import SearchError

EXTRACT_ROLE = "claim_extract"
# After one of these the next claim would fail the same way, so no more credits are spent.
FATAL_STOPS = ("search_failed", "model_unavailable", "kill_switch")
# With num_ctx 8192 and 3000 answer tokens, about this much article text fits a local model.
LONG_ARTICLE_CHARS = 16_000


@dataclass(frozen=True)
class Article:
    text: str
    url: str | None
    date: datetime


def _build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(prog="analyze_article", description=__doc__.split("\n")[0])
    source = p.add_mutually_exclusive_group(required=True)
    source.add_argument("--article", help="UTF-8 text file with the article")
    source.add_argument("--url", help="web page with the article (read through the Fetch Gateway)")
    p.add_argument("--source-url", help="with --article: where it came from (its site is skipped)")
    p.add_argument("--article-date", help="YYYY-MM-DD the article was published")
    p.add_argument("--max-claims", type=int, default=3, help="claims to research (1 to 10)")
    p.add_argument("--extract-max", type=int, default=6, help="claims to extract (1 to 30)")
    p.add_argument("--min-worthiness", type=float, default=0.0, help="0 to 1")
    p.add_argument("--extract-prompt-version", type=int)
    p.add_argument("--list-only", action="store_true", help="extract and list; no research")
    p.add_argument("--provider", choices=["searxng", "tavily", "fixture"])
    p.add_argument("--tavily-topic", choices=["general", "news"])
    p.add_argument("--max-rounds", type=int, default=3, help="searches per claim (1 to 5)")
    p.add_argument("--max-pages", type=int, default=4, help="pages read per claim (1 to 30)")
    p.add_argument("--min-origins", type=int, default=3)
    p.add_argument("--date-to", help="YYYY-MM-DD: ignore anything published after this day")
    p.add_argument("--exclude-fact-check", action="store_true")
    p.add_argument("--no-context-check", action="store_true")
    p.add_argument("--stance-version", type=int)
    p.add_argument("--max-llm-calls", type=int, default=100, help="model calls per claim")
    p.add_argument("--store-dir")
    p.add_argument("--cache", help="folder that saves searches and pages and reuses them")
    p.add_argument("--no-robots", action="store_true")
    p.add_argument("--config", default="config/models.yaml")
    p.add_argument("--tools-config", default="config/tools.yaml")
    add_challenge_arguments(p)
    add_plan_and_profile_arguments(p)
    p.add_argument("--policy", default="config/verification_policy.yaml")
    p.add_argument("--report", help="also write the results as a readable HTML file here")
    p.add_argument(
        "--write-article",
        choices=["off", "news", "verification_report", "explainer"],
        default="off",
        help="draft and audit an article from the verified claim ledger (A12-A15)",
    )
    p.add_argument("--article-out", help="optional JSON output path for the drafted article & gate")
    p.add_argument("--db", help="optional SQLite case-file path for persisting results")
    p.add_argument("--verbose", action="store_true", help="print every page and passage per claim")
    return p


def _bad_arguments(args: argparse.Namespace) -> str | None:
    checks = (
        (1 <= args.max_claims <= 10, "--max-claims must be 1 to 10."),
        (1 <= args.extract_max <= 30, "--extract-max must be 1 to 30."),
        (0.0 <= args.min_worthiness <= 1.0, "--min-worthiness must be 0 to 1."),
        (1 <= args.max_rounds <= 5, "--max-rounds must be 1 to 5."),
        (1 <= args.max_pages <= 30, "--max-pages must be 1 to 30."),
        (1 <= args.min_origins <= 10, "--min-origins must be 1 to 10."),
        (args.max_llm_calls >= 1, "--max-llm-calls must be at least 1."),
        (not (args.url and args.source_url), "--source-url is only for --article."),
    )
    return next((message for ok, message in checks if not ok), None)


def _day(value: str | None, flag: str) -> date | None:
    if not value:
        return None
    try:
        return date.fromisoformat(value)
    except ValueError:
        raise ValueError(f"{flag} must look like 2026-12-01.") from None


def _task(agent_id: str, version: str, objective: str, calls: int, now: datetime) -> AgentTask:
    return AgentTask(
        task_id=uuid7(), investigation_id=uuid7(), agent_id=agent_id, agent_version=version,
        prompt_version="manual", objective=objective,
        budget=BudgetSlice(max_llm_calls=calls, max_tokens=5_000_000, max_tool_calls=60, deadline=now, max_depth=2),
        idempotency_key=f"manual-{uuid7()}", created_at=now,
    )  # fmt: skip


def _context(
    bundle: Any,
    limits: BudgetLimits | int,
    clock: Any,
    *,
    governor: BudgetGovernor | None = None,
) -> AgentContext:
    budget_limits = (
        BudgetLimits(limits, 5_000_000, 60, 4, 3600) if isinstance(limits, int) else limits
    )
    return AgentContext(
        router=bundle.router,
        prompts=PromptRegistry(EXTRACT_PROMPTS, READER_PROMPTS, ANALYST_PROMPTS, PLANNER_PROMPTS),
        governor=governor or BudgetGovernor(budget_limits, name="article", clock=clock),
        clock=clock,
    )


async def _load_article(
    args: argparse.Namespace, fetch: FetchPort | None, out: TextIO, clock: Any
) -> Article | int:
    """The article, or the exit code when it cannot be had."""
    given = _day(args.article_date, "--article-date")
    published: datetime | None = None
    if args.article:
        try:
            text = Path(args.article).read_text(encoding="utf-8-sig")
        except (OSError, UnicodeDecodeError) as exc:
            _print(out, f"Cannot read the article file: {type(exc).__name__}: {exc}")
            return 2
        url = args.source_url
    else:
        if fetch is None:
            _print(out, "URL analysis requires a fetch provider.")
            return 2
        try:
            document = await fetch.fetch(args.url)
        except FetchFailed as exc:
            _print(out, f"Cannot read the article page: {exc.code}: {exc.detail}")
            return 1
        text, url = document.text, document.snapshot.final_url
        published = document.snapshot.published_at
    if not text.strip():
        _print(out, "The article is empty.")
        return 2
    if given:
        published = datetime(given.year, given.month, given.day, tzinfo=UTC)
    if published is None:
        published = clock.now()
        _print(
            out,
            "Note: the article date is unknown, so today is assumed (set it with --article-date).",
        )
    return Article(text=text, url=url, date=published)


NEAR_SHOWN = 4


def _why_not_counted(notes: Sequence[str]) -> str:
    """The last reason the code lowered it, else the model's own judgement."""
    for note in reversed(notes):
        if "lowered to context:" in note:
            return note.split("lowered to context:", 1)[1].strip()
        if note.startswith("context check changed"):
            return note.split(":", 1)[-1].strip()
    return "judged background only"


def _near_misses(output: Any) -> tuple[Quote, ...]:
    """For a claim with nothing for or against: what came closest, supports-then-lowered first."""
    copies = {o.group_id for o in output.origins if o.copy_of_input}
    context = [
        e for e in output.evidence if e.stance is Stance.CONTEXT or e.origin_group_id in copies
    ]
    why = {
        e.evidence_id: "same text as your article, so not an independent source"
        if e.origin_group_id in copies
        else _why_not_counted(output.judgements.get(str(e.evidence_id), []))
        for e in context
    }
    context.sort(key=lambda e: why[e.evidence_id] == "judged background only")
    return tuple(
        Quote(why[e.evidence_id], e.publisher, e.excerpt, e.url) for e in context[:NEAR_SHOWN]
    )


def _pages_line(output: Any) -> str:
    read = Counter(d.status for d in output.documents)
    return "Pages: " + (
        ", ".join(f"{n} {s.replace('_', ' ')}" for s, n in read.most_common()) or "none"
    )


def checked_claim(claim: Claim, output: Any, result: Any, as_of: date) -> CheckedClaim:
    by_id = {e.evidence_id: e for e in output.evidence}
    quotes = [
        Quote(kind, by_id[i].publisher, by_id[i].excerpt, by_id[i].url)
        for kind, ids in (
            ("Supports", result.key_evidence_ids),
            ("Refutes", result.refuting_evidence_ids),
        )
        for i in ids
    ]
    timing = time_line(claim, output, as_of)
    return CheckedClaim(
        claim.text,
        label=result.label.value,
        rule=result.rule_id,
        support=output.supporting_origins,
        refute=output.refuting_origins,
        quotes=tuple(quotes),
        near=() if quotes else _near_misses(output),
        pages=_pages_line(output),
        missing=tuple(result.missing_information),
        timing=timing.strip() if timing else None,
    )


def _list_claims(out: TextIO, title: str, claims: Sequence[Claim]) -> None:
    _print(out, title)
    for n, c in enumerate(claims, start=1):
        _print(
            out,
            f"  {n}. [{c.claim_type.value}, worthiness {c.check_worthiness:.2f}, impact {c.impact.value}] {c.text}",
        )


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
    started = time.perf_counter()
    closers: list[Any] = []
    try:
        date_to = _day(args.date_to, "--date-to")
        # Build the search provider first: a missing key should fail before minutes of model work.
        if search is None and not args.list_only:
            search = open_search(args, environ, search_transport, closers)
        if fetch is None and (args.url or not args.list_only):
            fetch = await open_fetch(args, clock, closers)
        article = await _load_article(args, fetch, out, clock)
        if isinstance(article, int):
            return article
        cache = ReplayCache(Path(args.cache)) if args.cache else None
        if cache and search is not None and fetch is not None:
            fetch = ReplayFetch(fetch, cache)
            source = (args.provider or "configured", args.tavily_topic or "general")
            search = ReplaySearch(search, cache, *source)

        if len(article.text) > LONG_ARTICLE_CHARS:
            _print(
                out,
                f"Note: the article has {len(article.text)} characters; a local model with num_ctx 8192 may not see all of it.",
            )
        limits = resolve_budget_limits(
            args.profile, args.profiles_config, max_llm_calls=args.max_llm_calls
        )
        ctx = _context(bundle, limits, clock)
        extraction = await ClaimExtractorAgent().execute(
            _task("A03", ClaimExtractorAgent.agent_version, "extract claims", limits.max_llm_calls, clock.now()),
            ClaimExtractionInput(
                article_id=uuid7(), article_text=article.text, article_date=article.date,
                source_url=article.url, max_claims=args.extract_max,
                prompt_version=args.extract_prompt_version,
            ),
            ctx,
        )  # fmt: skip
        if extraction.output is None:
            err = extraction.result.error
            _print(
                out,
                f"Claim extraction failed: {err.code.value if err else '?'}: {err.message if err else ''}",
            )
            return 1
        for warning in extraction.result.warnings:
            _print(out, f"  warning: {warning}")
        picked = select_claims(
            extraction.output.claims, args.max_claims, min_check_worthiness=args.min_worthiness
        )
        _list_claims(out, f"\nClaims to check ({len(picked.selected)}):", picked.selected)
        if picked.skipped:
            _print(out, f"Not checked ({len(picked.skipped)}):")
            for s in picked.skipped:
                _print(out, f"  [{s.reason}] {s.claim.text}")
        if args.list_only:
            return 0
        if not picked.selected:
            _print(out, "No claim in this article can be checked.")
            return 0
        ordered_claims = list(picked.selected)
        if args.plan != "off" and ordered_claims:
            plan_outcome = await InvestigationPlannerAgent().execute(
                _task(
                    "A02",
                    InvestigationPlannerAgent.agent_version,
                    "plan investigation",
                    limits.max_llm_calls,
                    clock.now(),
                ),
                InvestigationPlanInput(
                    claims=ordered_claims,
                    profile=args.profile or "standard",
                    use_template_only=(
                        args.plan == "template" or not ctx.router.has_role("plan_investigation")
                    ),
                ),
                ctx,
            )
            if plan_outcome.output is not None:
                by_id = {c.claim_id: c for c in ordered_claims}
                ordered_claims = [
                    by_id[p.claim_id]
                    for p in plan_outcome.output.plan.prioritized_claims
                    if p.claim_id in by_id
                ]
        if search is None or fetch is None:
            _print(out, "Research requires search and fetch providers.")
            return 2
        code = await _research_all(
            args,
            bundle,
            out,
            article,
            ordered_claims,
            search,
            fetch,
            date_to,
            started,
            [(s.claim.text, s.reason) for s in picked.skipped],
            limits,
        )
        if cache:
            _print(out, cache.summary())
        return code
    except SearchError as exc:
        _print(out, f"Search problem: {exc.code}: {exc.detail}")
        return 2
    except (ValueError, ConfigError, PolicyError, PromptError) as exc:
        _print(out, f"Problem: {exc}")
        return 2
    finally:
        await close_all(closers)


async def _research_all(
    args: argparse.Namespace,
    bundle: Any,
    out: TextIO,
    article: Article,
    claims: Sequence[Claim],
    search: SearchPort,
    fetch: FetchPort,
    date_to: date | None,
    started: float,
    skipped: Sequence[tuple[str, str]],
    limits: BudgetLimits,
) -> int:
    clock = SystemClock()
    policy = _load_policy(args.policy)
    skip = list(DEFAULT_SKIP_DOMAINS)
    own_site = domain_of(article.url) if article.url else ""
    if own_site:
        skip.append(own_site)
        _print(out, f"\nThe article's own site ({own_site}) is not used as evidence.")
    rows: list[str] = []
    checked: list[CheckedClaim] = []
    ledger: list[LedgerEntry] = []
    searches = fetches = calls = finished = 0
    stopped = False
    store = SqliteCaseStore(args.db, clock=clock) if args.db else None
    inv_id = uuid7()
    try:
        root_governor = (
            BudgetGovernor(limits, name="article", clock=clock) if args.profile else None
        )
        for number, claim in enumerate(claims, start=1):
            if stopped:
                rows.append(f"  {number}. not researched: {claim.text}")
                checked.append(
                    CheckedClaim(claim.text, note="Not researched: the run stopped early.")
                )
                continue
            _print(out, f"\n=== Claim {number} of {len(claims)}: {claim.text}")
            claim_gov = (
                root_governor.child(f"claim-{number}", limits)
                if root_governor is not None
                else None
            )
            claim_ctx = _context(bundle, limits, clock, governor=claim_gov)
            claim_plan = await build_claim_plan(
                args.plan, claim, claim_ctx, max_tool_calls=limits.max_tool_calls
            )
            inp = ResearchInput(
                claim=claim, max_rounds=args.max_rounds, max_pages=args.max_pages,
                min_decisive_origins=args.min_origins, date_to=date_to, skip_domains=skip,
                exclude_fact_check=args.exclude_fact_check, check_context=not args.no_context_check,
                stance_prompt_version=args.stance_version, input_text=article.text,
                challenge_rounds=args.challenge_rounds, challenge_pages=args.challenge_pages,
                link_attribution=not args.no_attribution, plan=claim_plan,
            )  # fmt: skip
            claim_started = time.perf_counter()
            outcome = await ResearchAgent(search, fetch, challenge_rule(args.challenge, claim, policy, article.date.date())).execute(
                _task("A04", ResearchAgent.agent_version, "research claim", limits.max_llm_calls, clock.now()),
                inp,
                claim_ctx,
            )  # fmt: skip
            output = outcome.output
            if output is None:
                err = outcome.result.error
                reason = f"{err.code.value}: {err.message}" if err else "unknown error"
                _print(out, f"Research failed: {reason}")
                rows.append(f"  {number}. research failed ({reason}): {claim.text}")
                checked.append(CheckedClaim(claim.text, note=f"Research failed: {reason}"))
                continue
            finished += 1
            searches += output.searches
            fetches += output.fetches
            calls += outcome.result.usage.llm_calls
            if args.verbose:
                _report(out, outcome.result, output, True, time.perf_counter() - claim_started)
            else:
                for w in outcome.result.warnings:
                    _print(out, f"  warning: {w}")
            _print(out, research_line(output))
            _print_verdict(out, claim, output, policy, article.date.date(), plan=claim_plan)
            result = verdict_for(claim, output, policy, article.date.date(), plan=claim_plan)
            ledger.append(LedgerEntry(claim=claim, verification=result, evidence=output.evidence))
            if store is not None:
                store.save_verification(result)
            checked.append(checked_claim(claim, output, result, article.date.date()))
            rows.append(
                f"  {number}. {result.label.value} (rule {result.rule_id}; origins for/against "
                f"{output.supporting_origins}/{output.refuting_origins}): {claim.text}"
            )
            fatal = next(
                (r for r in (output.stop_reason, output.challenge_stop) if r in FATAL_STOPS), None
            )
            stopped = fatal is not None
            if stopped:
                _print(out, f"Stopping here: {fatal} would repeat for the next claim.")
        _print(out, "\n=== Summary (one verdict per claim, none for the article as a whole)")
        for row in rows:
            _print(out, row)
        _print(
            out,
            f"Searches: {searches}; pages fetched: {fetches}; research model calls: {calls}; total time: {time.perf_counter() - started:.0f}s.",
        )
        _print(out, "Labels are UNCALIBRATED drafts from untested defaults.")
        if store is not None:
            now_dt = clock.now()
            store.save_investigation_payload(
                investigation_id=inv_id,
                stage="completed" if finished else "failed",
                profile=args.profile or "standard",
                article_url=article.url,
                article_date=article.date,
                checkpoint_json="{}",
                created_at=now_dt,
                updated_at=now_dt,
            )
            for c in claims:
                store.save_claim(c, investigation_id=inv_id)
        if args.write_article != "off" and ledger:
            ed = await run_editorial_pipeline(
                ledger,
                bundle.router,
                investigation_id=inv_id,
                genre=args.write_article,
                min_supported_claims=1,
                deterministic_only=not bundle.router.has_role("write_news"),
                prompts=default_prompt_registry(),
                clock=clock,
            )
            if ed.refused:
                _print(out, f"\nEditorial draft refused: {ed.refusal_reason}")
            elif ed.gate is not None:
                _print(
                    out,
                    f"\nEditorial gate: {ed.gate.decision} (status {ed.gate.article.status}) — "
                    f"{ed.gate.article.headline}",
                )
                if store is not None:
                    store.save_article(ed.gate.article, investigation_id=inv_id)
                if args.article_out:
                    out_file = Path(args.article_out)
                    out_file.parent.mkdir(parents=True, exist_ok=True)
                    out_file.write_text(ed.gate.model_dump_json(indent=2), encoding="utf-8")
                    _print(out, f"Editorial output written to {out_file}")
        if args.report:
            page = render_report(article.url or args.article, article.date.date(), checked, skipped)
            try:
                target = Path(args.report)
                target.parent.mkdir(parents=True, exist_ok=True)
                target.write_text(page, encoding="utf-8")
            except OSError as exc:
                _print(out, f"Could not write the report: {type(exc).__name__}: {exc}")
                return 1
            _print(out, f"Report written to {target}")
        return 0 if finished else 1
    finally:
        if store is not None:
            store.close()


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
    problem = _bad_arguments(args)
    if problem:
        _print(stream, problem)
        return 2
    try:
        config = load_models_config(args.config)
        needed = (EXTRACT_ROLE,) if args.list_only else (EXTRACT_ROLE, *ROLES)
        missing = [r for r in needed if r not in config.roles]
        if missing:
            raise ConfigError(f"roles missing in {args.config}: {', '.join(missing)}")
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
