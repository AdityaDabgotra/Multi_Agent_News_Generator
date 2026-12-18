"""Try the evidence pipeline by hand: fetch a page, find passages, judge them against a claim.

python -m meridian.cli.try_evidence --url URL --claim "The bank raised rates by 25 basis points."
python -m meridian.cli.try_evidence --snapshot-id UUID --claim "..." [--store-dir data/snapshots]

Needs a running local model (see config/models.yaml; roles reader_extract, evidence_stance and
evidence_context). With --url the page goes through the Fetch Gateway and is stored as a snapshot
first (the same as ``try_snapshot get``). Steps: (1) the quarantined reader proposes passages and
code keeps only those that occur verbatim in the page; (2) the evidence analyst judges each
passage against the claim, code verifies the quote and may weaken the stance. Nothing here
decides whether the claim is true: that is the decision table's job, with MANY sources.

Exit codes: 0 success, 1 failure (fetch, model, budget), 2 configuration or input problem.
"""

from __future__ import annotations

import argparse
import asyncio
import sys
import time
from collections.abc import Mapping, Sequence
from pathlib import Path
from typing import Any, TextIO
from uuid import UUID

from meridian.agents import AgentContext
from meridian.agents.a04_reader import PROMPTS_DIR as READER_PROMPTS
from meridian.agents.a04_reader import PassageReaderAgent, ReaderInput
from meridian.agents.a05_evidence_analyst import PROMPTS_DIR as ANALYST_PROMPTS
from meridian.agents.a05_evidence_analyst import (
    EvidenceAnalysisInput,
    EvidenceAnalystAgent,
    PassageRef,
)
from meridian.core import PROFILES, BudgetGovernor, SystemClock, load_dotenv, uuid7
from meridian.core.errors import ConfigError
from meridian.evidence import FileSnapshotStore, SnapshotError
from meridian.ingestion import SnapshotsConfig, fetch_and_snapshot, load_snapshots_config
from meridian.models import build_router, load_models_config
from meridian.prompting import PromptRegistry
from meridian.schemas import AgentTask, BudgetSlice, Claim, ClaimType, Impact, SourceType
from meridian.tools.extract import ExtractionError, load_extract_config
from meridian.tools.fetch_gateway import FetchConfig, FetchError, FetchGateway, load_fetch_config

ROLES = ("reader_extract", "evidence_stance", "evidence_context")


def _print(out: TextIO, text: str = "") -> None:
    out.write(text + "\n")


def _build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(prog="try_evidence", description=__doc__.split("\n")[0])
    source = p.add_mutually_exclusive_group(required=True)
    source.add_argument("--url", help="page to fetch, snapshot and analyze")
    source.add_argument("--snapshot-id", help="an already stored snapshot")
    p.add_argument("--claim", required=True, help="the claim to judge the page against")
    p.add_argument("--question", help="question for the reader (default: derived from the claim)")
    p.add_argument("--publisher", help="publisher name (default: the page's host)")
    p.add_argument(
        "--source-type",
        default="secondary",
        choices=[t.value for t in SourceType],
        help="what kind of source this page is (limits how 'primary' evidence can be)",
    )
    p.add_argument("--max-passages", type=int, default=3)
    p.add_argument("--no-context-check", action="store_true")
    p.add_argument(
        "--stance-version", type=int, help="evidence_stance prompt version (default: pinned)"
    )
    p.add_argument("--store-dir", help="snapshot directory (default from config/tools.yaml)")
    p.add_argument("--no-robots", action="store_true")
    p.add_argument("--config", default="config/models.yaml", help="models config")
    p.add_argument("--tools-config", default="config/tools.yaml")
    p.add_argument("--profile", default="standard", choices=sorted(PROFILES))
    p.add_argument("--verbose", action="store_true", help="show dropped passages and every note")
    return p


def _task(agent_id: str, version: str, prompt: str, now: Any) -> AgentTask:
    return AgentTask(
        task_id=uuid7(),
        investigation_id=uuid7(),
        agent_id=agent_id,
        agent_version=version,
        prompt_version=prompt,
        objective="manual live check",
        budget=BudgetSlice(
            max_llm_calls=40, max_tokens=500_000, max_tool_calls=0, deadline=now, max_depth=1
        ),
        idempotency_key=f"manual-{uuid7()}",
        created_at=now,
    )


async def _load_snapshot(args: argparse.Namespace, out: TextIO, clock: SystemClock) -> Any:
    tools = Path(args.tools_config)
    base = load_snapshots_config(tools) if tools.exists() else SnapshotsConfig()
    directory = args.store_dir or base.directory
    store = FileSnapshotStore(directory)
    if args.snapshot_id:
        return store, store.get(UUID(args.snapshot_id))
    fetch_config = load_fetch_config(tools) if tools.exists() else FetchConfig()
    if args.no_robots:
        fetch_config = fetch_config.model_copy(update={"respect_robots": False})
    extract_config = load_extract_config(tools) if tools.exists() else None
    async with FetchGateway(fetch_config, clock=clock) as gateway:
        outcome = await fetch_and_snapshot(
            gateway, args.url, store, extract_config=extract_config, store_raw=False
        )
    return store, outcome.snapshot


async def _run(args: argparse.Namespace, bundle: Any, out: TextIO) -> int:
    clock = SystemClock()
    try:
        store, snapshot = await _load_snapshot(args, out, clock)
        text = store.get_text(snapshot.snapshot_id)  # integrity-checked read
    except FetchError as exc:
        _print(out, f"Fetch failed: {exc.code}\n  {exc.detail}")
        return 1
    except ExtractionError as exc:
        _print(out, f"Extraction failed: {exc.code}\n  {exc.detail}")
        return 1
    except (SnapshotError, ValueError) as exc:
        _print(out, f"Snapshot problem: {exc}")
        return 2
    claim_text = " ".join(args.claim.split())
    if not 10 <= len(claim_text) <= 600:
        _print(out, "The claim must be 10 to 600 characters long.")
        return 2
    ctx = AgentContext(
        router=bundle.router,
        prompts=PromptRegistry(READER_PROMPTS, ANALYST_PROMPTS),
        governor=BudgetGovernor(PROFILES[args.profile], name="evidence", clock=clock),
        clock=clock,
    )
    now = clock.now()
    _print(out, f"Page: {snapshot.final_url}")
    _print(out, f"Snapshot {snapshot.snapshot_id}: {snapshot.text_chars} characters")
    _print(out, f"Claim: {claim_text}")
    started = time.perf_counter()

    reader_in = ReaderInput(
        snapshot_id=snapshot.snapshot_id,
        text_sha256=snapshot.text_sha256,
        text=text,
        source_url=snapshot.final_url,
        question=args.question or claim_text,
        max_passages=args.max_passages,
    )
    read = await PassageReaderAgent().execute(
        _task("A04", PassageReaderAgent.agent_version, "reader_extract", now), reader_in, ctx
    )
    if read.output is None or read.result.error is not None:
        message = read.result.error.message if read.result.error else "no output"
        _print(out, f"Reader failed: {message}")
        return 1
    _print(out, f"Reader: {read.result.summary}")
    for warning in read.result.warnings:
        _print(out, f"  warning: {warning}")
    if args.verbose:
        for dropped in read.output.dropped_details:
            _print(out, f"  dropped [{dropped.reason}] {dropped.text!r}")
    if not read.output.passages:
        _print(out, "No verbatim passage was found, so there is no evidence from this page.")
        return 0
    for n, passage in enumerate(read.output.passages, start=1):
        _print(out, f"  passage {n} [{passage.start}:{passage.end}] relevance={passage.relevance}")
        _print(out, f"    {passage.text!r}")

    analysis_in = EvidenceAnalysisInput(
        claim=Claim(
            claim_id=uuid7(),
            article_id=uuid7(),
            text=claim_text,
            original_span=(0, len(claim_text)),
            claim_type=ClaimType.EVENT,
            check_worthiness=0.5,
            verifiable=True,
            impact=Impact.LOW,
        ),
        snapshot=snapshot,
        text=text,
        passages=[PassageRef(start=p.start, end=p.end) for p in read.output.passages],
        source_id=uuid7(),
        publisher=args.publisher
        or (snapshot.final_url.split("/")[2] if "//" in snapshot.final_url else "unknown"),
        source_type=SourceType(args.source_type),
        check_context=not args.no_context_check,
        stance_prompt_version=args.stance_version,
    )
    judged = await EvidenceAnalystAgent().execute(
        _task("A05", EvidenceAnalystAgent.agent_version, "evidence_stance", now), analysis_in, ctx
    )
    if judged.output is None or judged.result.error is not None:
        message = judged.result.error.message if judged.result.error else "no output"
        _print(out, f"Analyst failed: {message}")
        return 1
    _print(out, f"Analyst: {judged.result.summary}")
    for item in judged.output.items:
        head = f"  [{item.start}:{item.end}] {item.outcome}"
        if item.evidence is not None:
            ev = item.evidence
            head += (
                f" stance={ev.stance.value} directness={ev.directness.value}"
                f" (model said {item.model_stance.value if item.model_stance else '?'})"
            )
        elif item.reason:
            head += f" ({item.reason})"
        _print(out, head)
        if item.evidence is not None:
            ev = item.evidence
            _print(
                out, f"    quote [{ev.excerpt_char_start}:{ev.excerpt_char_end}]: {ev.excerpt!r}"
            )
        if item.reason and args.verbose:
            _print(out, f"    model's quote: {item.model_quote!r}")
        for fact in item.facts:
            _print(out, f"    fact [{fact.status}] {fact.fact}")
        for note in item.notes:
            _print(out, f"    note: {note}")
        if item.attributed_to:
            _print(out, f"    attributed to: {item.attributed_to}")
        for diff in item.scope_differences:
            _print(out, f"    differs from the claim: {diff}")
    for warning in judged.result.warnings:
        _print(out, f"  warning: {warning}")
    usage = read.result.usage.plus(judged.result.usage)
    _print(
        out,
        f"Usage: calls={usage.llm_calls} tokens in/out={usage.tokens_in}/{usage.tokens_out} "
        f"models={usage.model_ids} wall={time.perf_counter() - started:.1f}s",
    )
    return 0


def main(
    argv: Sequence[str] | None = None,
    *,
    transport: Any | None = None,
    environ: Mapping[str, str] | None = None,
    out: TextIO | None = None,
) -> int:
    load_dotenv()  # keys from a .env file, if there is one
    stream = out if out is not None else sys.stdout
    if out is None and hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")
    args = _build_parser().parse_args(argv)
    try:
        config = load_models_config(args.config)
        missing = [r for r in ROLES if r not in config.roles]
        if missing:
            raise ConfigError(
                f"roles missing in {args.config}: {', '.join(missing)} "
                "(copy them from the shipped config/models.yaml)"
            )
        bundle = build_router(config, environ=environ, transport=transport)
    except ConfigError as exc:
        _print(stream, f"Configuration problem: {exc}")
        return 2

    async def go() -> int:
        try:
            return await _run(args, bundle, stream)
        finally:
            await bundle.aclose()

    return asyncio.run(go())


if __name__ == "__main__":
    raise SystemExit(main())
