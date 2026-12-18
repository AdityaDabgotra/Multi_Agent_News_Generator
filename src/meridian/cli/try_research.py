# ruff: noqa: E501
"""Run the first end-to-end research loop by hand: claim -> search -> fetch -> read -> judge.

python -m meridian.cli.try_research --claim "The bank raised rates by 25 basis points on Tuesday."
    [--provider tavily --tavily-topic news] [--max-pages 5] [--min-sites 3] [--date-to 2026-12-01]

Needs a running local model (roles reader_extract, evidence_stance, evidence_context in
config/models.yaml) and, for --provider tavily, TAVILY_API_KEY in the environment. Every search costs
one Tavily credit; every page is fetched through the Fetch Gateway and stored as a snapshot. The
output is a table of what each site says about the claim. It is NOT a verdict: a verdict needs
independent origin analysis and the decision table (later steps). Sites are counted by host name.

Exit codes: 0 finished (also when it stopped early: read the stop reason), 1 failure, 2 input or config.
"""

from __future__ import annotations

import argparse
import asyncio
import sys
import time
from collections import Counter
from collections.abc import Callable, Mapping, Sequence
from datetime import date
from pathlib import Path
from typing import Any, TextIO

from meridian.agents import AgentContext
from meridian.agents.a02_planner import (
    PROMPTS_DIR as PLANNER_PROMPTS,
)
from meridian.agents.a02_planner import (
    ClaimPlan,
    ClaimPlanInput,
    ClaimPlannerAgent,
    template_claim_plan,
)
from meridian.agents.a04_reader import PROMPTS_DIR as READER_PROMPTS
from meridian.agents.a04_research import (
    FetchedDocument,
    FetchFailed,
    FetchPort,
    ResearchAgent,
    ResearchInput,
    SearchFailed,
    SearchItem,
    SearchPort,
)
from meridian.agents.a05_evidence_analyst import PROMPTS_DIR as ANALYST_PROMPTS
from meridian.core import (
    BudgetGovernor,
    BudgetLimits,
    SystemClock,
    load_dotenv,
    load_profiles,
    uuid7,
)
from meridian.core.errors import ConfigError, PolicyError
from meridian.evidence import FileSnapshotStore, SnapshotError
from meridian.evidence.temporal import temporal_flags, time_reference
from meridian.ingestion import SnapshotsConfig, fetch_and_snapshot, load_snapshots_config
from meridian.models import build_router, load_models_config
from meridian.prompting import PromptError, PromptRegistry
from meridian.schemas import (
    AdversarialOutcome,
    AgentTask,
    BudgetSlice,
    Claim,
    ClaimType,
    Impact,
    Label,
    Stance,
    VerificationResult,
)
from meridian.synthesis import ResearchFacts, build_verification, coverage_from_plan
from meridian.tools.extract import ExtractionError, load_extract_config
from meridian.tools.fetch_gateway import FetchConfig, FetchError, FetchGateway, load_fetch_config
from meridian.tools.search import (
    SearchConfig,
    SearchError,
    SearchQuery,
    build_provider,
    load_search_config,
)
from meridian.verification import VerificationPolicy, default_policy, load_policy

ROLES = ("reader_extract", "evidence_stance", "evidence_context")


def _print(out: TextIO, text: str = "") -> None:
    out.write(text + "\n")


class SearchProviderPort:
    """Adapts a ``tools.search`` provider to the loop's ``SearchPort``."""

    def __init__(self, provider: Any) -> None:
        self._provider = provider

    async def search(
        self, query: str, *, max_results: int, date_to: date | None
    ) -> list[SearchItem]:
        try:
            response = await self._provider.search(
                SearchQuery(text=query[:300], max_results=max_results, date_to=date_to)
            )
        except SearchError as exc:
            raise SearchFailed(exc.code, exc.detail, retryable=exc.retryable) from exc
        return [
            SearchItem(url=h.url, title=h.title, snippet=h.snippet, published_at=h.published_at)
            for h in response.hits
        ]


class GatewayFetchPort:
    """Fetch through the Fetch Gateway, store a snapshot, return its checked text."""

    def __init__(
        self, gateway: FetchGateway, store: FileSnapshotStore, extract_config: Any
    ) -> None:
        self._gateway = gateway
        self._store = store
        self._extract_config = extract_config

    async def fetch(self, url: str) -> FetchedDocument:
        try:
            outcome = await fetch_and_snapshot(
                self._gateway,
                url,
                self._store,
                extract_config=self._extract_config,
                store_raw=False,
            )
            text = self._store.get_text(outcome.snapshot.snapshot_id)
        except FetchError as exc:
            raise FetchFailed(str(exc.code), str(exc.detail)[:200]) from exc
        except ExtractionError as exc:
            raise FetchFailed(str(exc.code), str(exc.detail)[:200]) from exc
        except (SnapshotError, ValueError) as exc:
            raise FetchFailed("snapshot_error", str(exc)[:200]) from exc
        return FetchedDocument(snapshot=outcome.snapshot, text=text)


def _build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(prog="try_research", description=__doc__.split("\n")[0])
    p.add_argument("--claim", required=True, help="the claim to research (10 to 600 characters)")
    p.add_argument("--provider", choices=["searxng", "tavily", "fixture"], help="search provider")
    p.add_argument("--tavily-topic", choices=["general", "news"])
    p.add_argument("--max-rounds", type=int, default=3, help="search queries to run (1 to 5)")
    p.add_argument("--max-pages", type=int, default=5, help="pages to read in total (1 to 30)")
    p.add_argument(
        "--max-fetches", type=int, help="fetch attempts incl. failures (default: 2 x max-pages)"
    )
    p.add_argument(
        "--min-origins",
        "--min-sites",
        dest="min_origins",
        type=int,
        default=3,
        help="stop when this many independent origins support or refute",
    )
    p.add_argument("--date-to", help="YYYY-MM-DD: ignore anything published after this day")
    p.add_argument("--exclude-fact-check", action="store_true")
    p.add_argument("--no-context-check", action="store_true")
    p.add_argument("--stance-version", type=int)
    p.add_argument("--max-llm-calls", type=int, default=200)
    p.add_argument("--store-dir")
    p.add_argument("--no-robots", action="store_true")
    p.add_argument("--config", default="config/models.yaml", help="models config")
    p.add_argument("--tools-config", default="config/tools.yaml")
    p.add_argument(
        "--policy", default="config/verification_policy.yaml", help="decision-table thresholds"
    )
    p.add_argument("--no-verdict", action="store_true", help="print the evidence only")
    p.add_argument("--verbose", action="store_true")
    add_challenge_arguments(p)
    add_plan_and_profile_arguments(p)
    p.add_argument("--claim-date", help="YYYY-MM-DD the claim was made (default: today)")
    return p


def _search_config(args: argparse.Namespace) -> SearchConfig:
    path = Path(args.tools_config)
    base = load_search_config(path) if path.exists() else SearchConfig()
    updates: dict[str, Any] = {}
    if args.provider:
        updates["provider"] = args.provider
    if args.tavily_topic:
        updates["tavily_topic"] = args.tavily_topic
    return SearchConfig.model_validate({**base.model_dump(), **updates}) if updates else base


COMPLETE_STOPS = ("enough_origins", "max_pages", "queries_exhausted")
MIN_CHALLENGE_PAGES = 2  # fewer pages than this cannot show there is no counter-evidence


def _load_policy(path: str) -> VerificationPolicy:
    return load_policy(path) if Path(path).exists() else default_policy()


def _print_key(out: TextIO, kind: str, item: Any, why: Sequence[str] = ()) -> None:
    """The whole quote and its page, so a person can check the judgement."""
    _print(out, f"  key {kind}: {item.publisher}: {item.excerpt!r}")
    _print(out, f"    {item.url}")
    if len(why) > 1:  # more than the model's own answer: the code changed or noted something
        _print(out, f"    why: {'; '.join(why)}")


CHALLENGED_LABELS = (Label.SUPPORTED, Label.STRONGLY_SUPPORTED, Label.PARTIALLY_SUPPORTED)


def adversarial_outcome(output: Any) -> AdversarialOutcome:
    """What the refutation-seeking round found, decided by code from its evidence."""
    copies = {o.group_id for o in output.origins if o.copy_of_input}
    new = set(output.challenge_evidence_ids)
    if any(
        e.evidence_id in new and e.stance is Stance.REFUTES and e.origin_group_id not in copies
        for e in output.evidence
    ):
        return AdversarialOutcome.FOUND_REFUTATION
    # A round that read nothing, or was cut off, has not shown that there is nothing to find.
    enough = output.challenge_pages_read >= MIN_CHALLENGE_PAGES
    if enough and output.challenge_stop in COMPLETE_STOPS:
        return AdversarialOutcome.NONE_FOUND
    return AdversarialOutcome.NOT_RUN


def challenge_rule(
    mode: str, claim: Claim, policy: VerificationPolicy, as_of: date | None = None
) -> Callable[[Any], bool] | None:
    """When to look for counter-evidence: never, always, or if the claim is about to be upheld."""
    if mode == "off":
        return None
    if mode == "always":
        return lambda output: True
    return lambda output: verdict_for(claim, output, policy, as_of).label in CHALLENGED_LABELS


def add_challenge_arguments(p: argparse.ArgumentParser) -> None:
    p.add_argument(
        "--challenge",
        choices=["auto", "always", "off"],
        default="auto",
        help="refutation search; auto = only when the claim would be upheld",
    )
    p.add_argument("--challenge-rounds", type=int, default=2, choices=range(1, 5))
    p.add_argument("--challenge-pages", type=int, default=3, choices=range(1, 11))
    p.add_argument(
        "--no-attribution",
        action="store_true",
        help="do not merge pages that cite one outlet or rest on one person's statement",
    )


def add_plan_and_profile_arguments(p: argparse.ArgumentParser) -> None:
    p.add_argument(
        "--plan",
        choices=["off", "template", "auto"],
        default="off",
        help="A02 verification planning: off, deterministic template, or LLM with template fallback",
    )
    p.add_argument(
        "--profile",
        choices=["lightweight", "standard", "breaking", "deep"],
        help="budget profile name from --profiles-config",
    )
    p.add_argument(
        "--profiles-config",
        default="config/profiles.yaml",
        help="budget profiles YAML file",
    )


def resolve_budget_limits(
    profile: str | None, profiles_config: str, *, max_llm_calls: int
) -> BudgetLimits:
    if profile is None:
        return BudgetLimits(max_llm_calls, 5_000_000, 60, 4, 3600)
    profiles = load_profiles(profiles_config)
    if profile not in profiles:
        raise ConfigError(f"unknown budget profile {profile!r} in {profiles_config}")
    return profiles[profile]


async def build_claim_plan(
    mode: str,
    claim: Claim,
    ctx: AgentContext,
    *,
    max_tool_calls: int,
) -> ClaimPlan | None:
    if mode == "off":
        return None
    template_only = mode == "template" or not ctx.router.has_role("plan_claim")
    now = ctx.clock.now()
    task = AgentTask(
        task_id=uuid7(),
        investigation_id=uuid7(),
        agent_id="A02",
        agent_version=ClaimPlannerAgent.agent_version,
        prompt_version="plan_claim",
        objective="plan claim verification",
        budget=BudgetSlice(
            max_llm_calls=3,
            max_tokens=10_000,
            max_tool_calls=0,
            deadline=now,
            max_depth=2,
        ),
        idempotency_key=f"plan-{claim.claim_id}-{uuid7()}",
        created_at=now,
    )
    outcome = await ClaimPlannerAgent().execute(
        task,
        ClaimPlanInput(
            claim=claim,
            max_tool_calls=max_tool_calls,
            use_template_only=template_only,
        ),
        ctx,
    )
    if outcome.output is not None:
        return outcome.output.plan
    return template_claim_plan(claim, max_tool_calls=max_tool_calls)


def stop_reason_detail(output: Any) -> str | None:
    """The last error message behind a model or search failure, if one was recorded."""
    errors = [d.detail for d in output.documents if d.status == "model_failed" and d.detail]
    errors += [q.error for q in output.queries if q.error]
    return errors[-1] if errors else None


def research_line(output: Any) -> str:
    """One line on what the research did, so a weak verdict can be explained."""
    pages = Counter(d.status for d in output.documents)
    left_out: Counter[str] = Counter()
    for q in output.queries:
        left_out.update(q.left_out)
    parts = [", ".join(f"{n} {s}" for s, n in pages.most_common()) or "none"]
    if left_out:
        parts.append(
            "results left out: " + ", ".join(f"{n} {s}" for s, n in left_out.most_common())
        )
    parts.append(f"stopped: {output.stop_reason}")
    parts.append(
        f"refutation search: {adversarial_outcome(output).value}, "
        f"{output.challenge_pages_read} page(s)"
    )
    line = f"  Pages: {'; '.join(parts)}."
    errors = [d.detail for d in output.documents if d.status == "model_failed" and d.detail]
    if errors:  # the last one is usually the reason the run stopped
        line += f"\n  Model error: {errors[-1]}"
    return line


def _support_dates(output: Any) -> list[date | None]:
    """Publication days of the supporting passages that are counted."""
    copies = {o.group_id for o in output.origins if o.copy_of_input}
    return [
        e.published_at.date() if e.published_at else None
        for e in output.evidence
        if e.stance is Stance.SUPPORTS and e.origin_group_id not in copies
    ]


def time_line(claim: Claim, output: Any, as_of: date) -> str | None:
    """What day the claim points at and how that compares with its support."""
    reference = time_reference(claim.text, as_of)
    if reference is None:
        return None
    dates = _support_dates(output)
    known = [d for d in dates if d is not None]
    newest = max(known).isoformat() if known else "unknown"
    flags = ", ".join(sorted(f.value for f in temporal_flags(reference, dates)))
    return (
        f"  time: {reference.phrase!r} read on {as_of} means {reference.day}; newest dated "
        f"supporting page: {newest}" + (f"  -> {flags}" if flags else "")
    )


def _plan_coverage(plan: ClaimPlan | None, output: Any) -> float | None:
    if plan is None:
        return None
    must_total = sum(1 for q in plan.questions if q.must_answer)
    opt_total = len(plan.questions) - must_total
    answered = set(getattr(output, "answered_question_ids", ()))
    must_answered = sum(1 for q in plan.questions if q.must_answer and q.question_id in answered)
    opt_answered = sum(1 for q in plan.questions if not q.must_answer and q.question_id in answered)
    expected_types = {t for q in plan.questions for t in q.evidence_types}
    seen_types = set(getattr(output, "seen_source_types", ()))
    return coverage_from_plan(
        must_answer_total=must_total,
        must_answer_answered=must_answered,
        optional_total=opt_total,
        optional_answered=opt_answered,
        expected_source_types=expected_types,
        seen_source_types=seen_types,
        complete=output.stop_reason in COMPLETE_STOPS,
    )


def verdict_for(
    claim: Claim,
    output: Any,
    policy: VerificationPolicy,
    as_of: date | None = None,
    *,
    plan: ClaimPlan | None = None,
) -> VerificationResult:
    """The decision table applied to one research run; copies of the input are left out."""
    copies = {o.group_id for o in output.origins if o.copy_of_input}
    independent = [o for o in output.origins if not o.copy_of_input]
    facts = ResearchFacts(
        origins_read=len(independent),
        complete=output.stop_reason in COMPLETE_STOPS,
        circular_origin_ids=frozenset(o.group_id for o in independent if o.circular),
    )
    return build_verification(
        claim,
        output.evidence,
        facts,
        now=SystemClock().now(),
        policy=policy,
        adversarial=adversarial_outcome(output),
        temporal_flags=(
            temporal_flags(time_reference(claim.text, as_of), _support_dates(output))
            if as_of
            else frozenset()
        ),
        excluded_evidence_ids={
            e.evidence_id for e in output.evidence if e.origin_group_id in copies
        },
        plan_coverage=_plan_coverage(plan, output),
    )


def _print_verdict(
    out: TextIO,
    claim: Claim,
    output: Any,
    policy: VerificationPolicy,
    as_of: date | None = None,
    *,
    plan: ClaimPlan | None = None,
) -> None:
    result = verdict_for(claim, output, policy, as_of, plan=plan)
    s = result.strength
    _print(out, "\nAutomatic verdict (decision table, no model chooses it):")
    _print(out, f"  {result.label.value}  (rule {result.rule_id}, policy {policy.version})")
    _print(
        out,
        f"  support: {s.n_support_groups} credible origin(s), mass {s.support_mass:.2f}; refute: {s.n_refute_groups} credible origin(s), mass {s.refute_mass:.2f}; coverage {s.coverage:.2f}",
    )
    by_id = {e.evidence_id: e for e in output.evidence}
    for evidence_id in result.key_evidence_ids:
        _print_key(out, "support", by_id[evidence_id], output.judgements.get(str(evidence_id), ()))
    for evidence_id in result.refuting_evidence_ids:
        _print_key(
            out, "refutation", by_id[evidence_id], output.judgements.get(str(evidence_id), ())
        )
    line = time_line(claim, output, as_of) if as_of else None
    if line:
        _print(out, line)
    for item in result.missing_information:
        _print(out, f"  missing: {item}")
    _print(
        out,
        "  UNCALIBRATED: source reliability, coverage and the thresholds are untested defaults; treat the label as a draft.",
    )


def _report(out: TextIO, result: Any, output: Any, verbose: bool, wall: float) -> None:
    for q in output.queries:
        extra = f", left out: {q.left_out}" if q.left_out else ""
        err = f"  ERROR {q.error}" if q.error else ""
        _print(
            out,
            f"Round {q.round}{' (refutation)' if q.challenge else ''}: {q.query!r} -> {q.results} results, {q.selected} selected{extra}{err}",
        )
    _print(out)
    for d in output.documents:
        info = f" ({d.detail})" if d.detail else ""
        _print(out, f"  [{d.status}] {d.domain}  {d.url}{info}")
    _print(out, "\nWhat each site says (by host name):")
    by_domain: dict[str, list[Any]] = {}
    ids = {e.evidence_id: e for e in output.evidence}
    for d in output.documents:
        by_domain.setdefault(d.domain, []).extend(ids[i] for i in d.evidence_ids)
    for s in output.domains:
        _print(out, f"  {s.domain}: supports={s.supports} refutes={s.refutes} context={s.context}")
        for e in by_domain.get(s.domain, []):
            when = e.published_at.date().isoformat() if e.published_at else "undated"
            _print(
                out,
                f"    [{e.stance.value}] ({e.evidence_type.value}, {e.directness.value}, {when}) {e.excerpt[:200]!r}",
            )
    if not output.domains:
        _print(out, "  (no evidence found)")
    _print(out, "\nIndependent origins (pages that copy one source count as ONE):")
    for n, o in enumerate(output.origins, start=1):
        flag = "  CIRCULAR SOURCING" if o.circular else ""
        if o.linked_by:
            flag += f"  JOINED, shared source: {'; '.join(o.linked_by)}"
        if o.copy_of_input:
            flag += "  COPY OF YOUR ARTICLE (not counted)"
        _print(
            out,
            f"  origin {n}: {', '.join(o.domains)}  [supports={o.supports} refutes={o.refutes} context={o.context}]{flag}",
        )
        if len(o.urls) > 1 and o.root_url:
            _print(out, f"    earliest or primary page: {o.root_url}")
    if not output.origins:
        _print(out, "  (no page was read)")
    usage = result.usage
    _print(
        out,
        f"\nStopped: {output.stop_reason}. Origins supporting: {output.supporting_origins}, refuting: {output.refuting_origins} (sites: {output.supporting_domains} / {output.refuting_domains}).",
    )
    _print(
        out,
        f"Searches (= Tavily credits when using Tavily): {output.searches}; pages fetched: {output.fetches}.",
    )
    _print(
        out,
        f"Model calls: {usage.llm_calls}; tokens in/out: {usage.tokens_in}/{usage.tokens_out}; models: {usage.model_ids}; wall time: {wall:.0f}s.",
    )
    for w in result.warnings:
        _print(out, f"  warning: {w}")
    _print(
        out,
        "Note: this is evidence, not a verdict. Origins are found by text reuse only (no citation links, translations or heavy paraphrase).",
    )


def open_search(
    args: argparse.Namespace,
    environ: Mapping[str, str] | None,
    transport: Any,
    closers: list[Any],
) -> SearchPort:
    provider = build_provider(_search_config(args), environ=environ, transport=transport)
    closers.append(provider)
    return SearchProviderPort(provider)


async def open_fetch(args: argparse.Namespace, clock: Any, closers: list[Any]) -> FetchPort:
    tools = Path(args.tools_config)
    snapshots = load_snapshots_config(tools) if tools.exists() else SnapshotsConfig()
    store = FileSnapshotStore(args.store_dir or snapshots.directory)
    fetch_config = load_fetch_config(tools) if tools.exists() else FetchConfig()
    if args.no_robots:
        fetch_config = fetch_config.model_copy(update={"respect_robots": False})
    gateway = FetchGateway(fetch_config, clock=clock)
    await gateway.__aenter__()
    closers.append(gateway)
    extract_config = load_extract_config(tools) if tools.exists() else None
    return GatewayFetchPort(gateway, store, extract_config)


async def close_all(closers: list[Any]) -> None:
    for closer in closers:
        if hasattr(closer, "aclose"):
            await closer.aclose()
        elif hasattr(closer, "__aexit__"):
            await closer.__aexit__(None, None, None)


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
    claim_text = " ".join(args.claim.split())
    if not 10 <= len(claim_text) <= 600:
        _print(out, "The claim must be 10 to 600 characters long.")
        return 2
    date_to = None
    if args.date_to:
        try:
            date_to = date.fromisoformat(args.date_to)
        except ValueError:
            _print(out, "--date-to must look like 2026-12-01.")
            return 2
    claim_date = clock.now().date()
    if args.claim_date:
        try:
            claim_date = date.fromisoformat(args.claim_date)
        except ValueError:
            _print(out, "--claim-date must look like 2026-12-01.")
            return 2
    closers: list[Any] = []
    try:
        if search is None:
            search = open_search(args, environ, search_transport, closers)
        if fetch is None:
            fetch = await open_fetch(args, clock, closers)
        limits = resolve_budget_limits(
            args.profile, args.profiles_config, max_llm_calls=args.max_llm_calls
        )
        ctx = AgentContext(
            router=bundle.router,
            prompts=PromptRegistry(READER_PROMPTS, ANALYST_PROMPTS, PLANNER_PROMPTS),
            governor=BudgetGovernor(limits, name="research", clock=clock),
            clock=clock,
        )
        claim = Claim(
            claim_id=uuid7(), article_id=uuid7(), text=claim_text, original_span=(0, len(claim_text)),
            claim_type=ClaimType.EVENT, check_worthiness=0.5, verifiable=True, impact=Impact.LOW,
        )  # fmt: skip
        plan = await build_claim_plan(args.plan, claim, ctx, max_tool_calls=limits.max_tool_calls)
        policy = None if args.no_verdict else _load_policy(args.policy)
        rule = challenge_rule(args.challenge, claim, policy, claim_date) if policy else None
        inp = ResearchInput(
            challenge_rounds=args.challenge_rounds, challenge_pages=args.challenge_pages,
            link_attribution=not args.no_attribution,
            claim=claim, max_rounds=args.max_rounds, max_pages=args.max_pages,
            max_fetch_attempts=args.max_fetches, min_decisive_origins=args.min_origins, date_to=date_to,
            exclude_fact_check=args.exclude_fact_check, check_context=not args.no_context_check,
            stance_prompt_version=args.stance_version, plan=plan,
        )  # fmt: skip
        now = clock.now()
        task = AgentTask(
            task_id=uuid7(), investigation_id=uuid7(), agent_id="A04", agent_version=ResearchAgent.agent_version,
            prompt_version="research", objective="manual research run",
            budget=BudgetSlice(max_llm_calls=limits.max_llm_calls, max_tokens=limits.max_tokens, max_tool_calls=limits.max_tool_calls, deadline=now, max_depth=limits.max_depth),
            idempotency_key=f"manual-{uuid7()}", created_at=now,
        )  # fmt: skip
        _print(out, f"Claim: {claim_text}")
        started = time.perf_counter()
        outcome = await ResearchAgent(search, fetch, rule).execute(task, inp, ctx)
        if outcome.output is None:
            err = outcome.result.error
            _print(
                out,
                f"Research failed: {err.code.value if err else '?'}: {err.message if err else ''}",
            )
            return 1
        _report(out, outcome.result, outcome.output, args.verbose, time.perf_counter() - started)
        _print(out, research_line(outcome.output))
        if policy:
            _print_verdict(out, claim, outcome.output, policy, claim_date, plan=plan)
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
    if (
        not 1 <= args.max_rounds <= 5
        or not 1 <= args.max_pages <= 30
        or not 1 <= args.min_origins <= 10
    ):
        _print(stream, "--max-rounds must be 1 to 5, --max-pages 1 to 30, --min-sites 1 to 10.")
        return 2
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
            return await _run(args, bundle, stream, search, fetch, environ, search_transport)
        finally:
            await bundle.aclose()

    return asyncio.run(go())


if __name__ == "__main__":
    raise SystemExit(main())
