# ruff: noqa: E501
"""Compare ``evidence_stance`` prompt versions on a hand-labelled set, with repeats.

python -m meridian.cli.eval_stance GOLD.jsonl --versions 1 2 --repeats 3

Each case is one claim and one passage; the stance step of A05 runs with the local model and the
result is compared with the label. The model is not deterministic, so every case runs several
times and the output shows each run. This is a DEV tool: it refuses the `test` split unless
--allow-test is given (the test split must stay untouched until final reporting). With a handful
of cases the numbers are indicative, never proof. Exit codes: 0 success, 1 model failure, 2 input.
"""

from __future__ import annotations

import argparse
import asyncio
import json
import sys
import time
from collections import Counter
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import Any, Literal, TextIO

from pydantic import BaseModel, ValidationError

from meridian.agents import AgentContext
from meridian.agents.a04_reader import PROMPTS_DIR as READER_PROMPTS
from meridian.agents.a05_evidence_analyst import PROMPTS_DIR as ANALYST_PROMPTS
from meridian.agents.a05_evidence_analyst import (
    EvidenceAnalysisInput,
    EvidenceAnalystAgent,
    PassageRef,
)
from meridian.core import BudgetGovernor, BudgetLimits, SystemClock, load_dotenv, uuid7
from meridian.core.errors import ConfigError
from meridian.evidence import build_snapshot
from meridian.models import build_router, load_models_config
from meridian.prompting import PromptRegistry
from meridian.schemas import AgentTask, BudgetSlice, Claim, ClaimType, Impact, SourceType, Stance


class GoldCase(BaseModel):
    id: str
    claim: str
    passage: str
    expected: Stance
    split: Literal["dev", "test"] = "dev"
    labelled_by: str = ""
    note: str = ""


@dataclass(frozen=True)
class RunResult:
    case_id: str
    version: int
    repeat: int
    raw: str  # the model's own stance, or "rejected"/"error"
    final: str  # after the code guards
    error: str = ""  # why the run produced no answer (budget, model, parsing)
    detail: str = ""  # the model's quote, checklist and notes of the checks (for --verbose)


def load_gold(path: Path) -> list[GoldCase]:
    cases: list[GoldCase] = []
    for number, line in enumerate(path.read_text(encoding="utf-8").splitlines(), start=1):
        if not line.strip():
            continue
        try:
            cases.append(GoldCase.model_validate(json.loads(line)))
        except (ValueError, ValidationError) as exc:
            raise ConfigError(f"{path}:{number}: {exc}") from exc
    ids = [c.id for c in cases]
    if len(ids) != len(set(ids)):
        raise ConfigError(f"{path}: duplicate case ids")
    return cases


def summarize(
    cases: Sequence[GoldCase], results: Sequence[RunResult], version: int
) -> dict[str, Any]:
    """Counts per prompt version, over every run (pure; tested without a model)."""
    expected = {c.id: c.expected.value for c in cases}
    all_runs = [r for r in results if r.version == version]
    errors = sum(1 for r in all_runs if r.raw == "error")
    runs = [r for r in all_runs if r.raw != "error"]  # only runs that produced an answer count
    total = len(runs)
    right = sum(1 for r in runs if r.raw == expected[r.case_id])
    false_support = sum(
        1 for r in runs if r.raw == "supports" and expected[r.case_id] != "supports"
    )
    false_refute = sum(1 for r in runs if r.raw == "refutes" and expected[r.case_id] != "refutes")
    missed_support = sum(
        1 for r in runs if expected[r.case_id] == "supports" and r.raw != "supports"
    )
    missed_refute = sum(1 for r in runs if expected[r.case_id] == "refutes" and r.raw != "refutes")
    per_case: dict[str, list[str]] = {}
    for r in runs:
        per_case.setdefault(r.case_id, []).append(r.raw)
    unstable = sum(1 for raws in per_case.values() if len(set(raws)) > 1)
    final_false_support = sum(
        1 for r in runs if r.final == "supports" and expected[r.case_id] != "supports"
    )
    return {
        "runs": total, "errors": errors, "right": right, "false_support": false_support, "false_refute": false_refute,
        "missed_support": missed_support, "missed_refute": missed_refute,
        "unstable_cases": unstable, "cases": len(per_case), "final_false_support": final_false_support,
    }  # fmt: skip


def _task(now: datetime) -> AgentTask:
    return AgentTask(
        task_id=uuid7(),
        investigation_id=uuid7(),
        agent_id="A05",
        agent_version=EvidenceAnalystAgent.agent_version,
        prompt_version="evidence_stance",
        objective="stance evaluation",
        budget=BudgetSlice(
            max_llm_calls=40, max_tokens=500_000, max_tool_calls=0, deadline=now, max_depth=1
        ),
        idempotency_key=f"eval-{uuid7()}",
        created_at=now,
    )


async def _one(
    case: GoldCase, version: int, ctx: AgentContext, now: datetime
) -> tuple[str, str, str, str]:
    snapshot, text = build_snapshot(
        url=f"https://gold.example/{case.id}",
        final_url=f"https://gold.example/{case.id}",
        retrieved_at=now,
        text=case.passage,
        extraction_method="trafilatura",
        extraction_quality=1.0,
        tool="eval_stance",
    )
    claim = Claim(
        claim_id=uuid7(), article_id=uuid7(), text=case.claim, original_span=(0, len(case.claim)),
        claim_type=ClaimType.EVENT, check_worthiness=0.5, verifiable=True, impact=Impact.LOW,
    )  # fmt: skip
    analysis = EvidenceAnalysisInput(
        claim=claim, snapshot=snapshot, text=text, passages=[PassageRef(start=0, end=len(text))],
        source_id=uuid7(), publisher="gold", source_type=SourceType.SECONDARY,
        check_context=False, stance_prompt_version=version,
    )  # fmt: skip
    outcome = await EvidenceAnalystAgent().execute(_task(now), analysis, ctx)
    if outcome.output is None or not outcome.output.items:
        error = outcome.result.error
        why = f"{error.code.value}: {error.message}" if error else "no output"
        return "error", "error", why[:200], ""
    item = outcome.output.items[0]
    detail = (
        f"quote={item.model_quote[:100]!r} facts={[f.status for f in item.facts]} "
        f"notes={item.notes}"
    )
    if item.outcome == "rejected":
        return "rejected", "rejected", item.reason or "", detail
    raw = item.model_stance.value if item.model_stance else "error"
    final = item.final_stance.value if item.final_stance else raw
    return raw, final, "", detail


def _build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(prog="eval_stance", description=__doc__.split("\n")[0])
    p.add_argument("gold", help="JSON Lines file of labelled cases")
    p.add_argument(
        "--versions", type=int, nargs="+", default=[1, 2], help="evidence_stance versions"
    )
    p.add_argument("--repeats", type=int, default=3)
    p.add_argument(
        "--verbose", action="store_true", help="show the model's quote, checklist, notes"
    )
    p.add_argument("--split", choices=["dev", "test"], default="dev")
    p.add_argument(
        "--allow-test", action="store_true", help="needed to touch the locked test split"
    )
    p.add_argument("--config", default="config/models.yaml")
    return p


def _print(out: TextIO, text: str = "") -> None:
    out.write(text + "\n")


async def _run(args: argparse.Namespace, cases: list[GoldCase], bundle: Any, out: TextIO) -> int:
    clock = SystemClock()
    # An evaluation makes many calls on purpose: its budget is not one investigation's budget.
    limits = BudgetLimits(100_000, 1_000_000_000, 0, 2, 7 * 86_400)
    ctx = AgentContext(
        router=bundle.router,
        prompts=PromptRegistry(READER_PROMPTS, ANALYST_PROMPTS),
        governor=BudgetGovernor(limits, name="eval", clock=clock),
        clock=clock,
    )
    total = len(cases) * args.repeats * len(args.versions)
    _print(
        out,
        f"{len(cases)} cases x {args.repeats} repeats x versions {args.versions} = {total} model calls",
    )
    started = time.perf_counter()
    results: list[RunResult] = []
    for version in args.versions:
        for repeat in range(1, args.repeats + 1):
            for case in cases:
                raw, final, error, detail = await _one(case, version, ctx, datetime.now(UTC))
                results.append(RunResult(case.id, version, repeat, raw, final, error, detail))
                _print(
                    out,
                    f"  @{version} run {repeat} {case.id}: expected={case.expected.value} got={raw}"
                    + (f" ({error})" if error else ""),
                )
                if args.verbose and detail:
                    _print(out, f"        {detail}")
    for version in args.versions:
        s = summarize(cases, results, version)
        _print(
            out,
            f"\nevidence_stance@{version}: {s['right']}/{s['runs']} answered runs match the label",
        )
        if s["errors"]:
            first = next(r.error for r in results if r.version == version and r.error)
            _print(
                out,
                f"  runs WITHOUT an answer (not counted above): {s['errors']}; first reason: {first}",
            )
        _print(out, f"  false supports: {s['false_support']}   false refutes: {s['false_refute']}")
        _print(
            out, f"  missed supports: {s['missed_support']}   missed refutes: {s['missed_refute']}"
        )
        _print(
            out, f"  cases whose answer changed between repeats: {s['unstable_cases']}/{s['cases']}"
        )
        _print(out, f"  false supports AFTER the code guards: {s['final_false_support']}")
        for case in cases:
            raws = [r.raw for r in results if r.version == version and r.case_id == case.id]
            mark = "ok " if all(x == case.expected.value for x in raws) else "-- "
            _print(
                out,
                f"    {mark}{case.id} expected={case.expected.value} got={Counter(raws).most_common()}",
            )
    _print(
        out,
        f"\nWall time {time.perf_counter() - started:.0f}s. Few cases and a non-deterministic model: indicative only.",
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
    if args.repeats < 1 or args.repeats > 10:
        _print(stream, "--repeats must be 1 to 10")
        return 2
    if args.split == "test" and not args.allow_test:
        _print(stream, "The test split is locked: pass --allow-test only for final reporting.")
        return 2
    try:
        cases = [c for c in load_gold(Path(args.gold)) if c.split == args.split]
        if not cases:
            raise ConfigError(f"no cases in split {args.split!r}")
        config = load_models_config(args.config)
        if "evidence_stance" not in config.roles:
            raise ConfigError(f"role evidence_stance missing in {args.config}")
        bundle = build_router(config, environ=environ, transport=transport)
    except (ConfigError, OSError) as exc:
        _print(stream, f"Problem: {exc}")
        return 2

    async def go() -> int:
        try:
            return await _run(args, cases, bundle, stream)
        finally:
            await bundle.aclose()

    return asyncio.run(go())


if __name__ == "__main__":
    raise SystemExit(main())
