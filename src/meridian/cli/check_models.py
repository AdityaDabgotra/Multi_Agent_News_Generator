"""Send one small request to the model of every role and report whether it answers.

Each role is asked with the SAME output schema it uses in real runs, because a provider can accept
a simple request and still reject that schema.

    python -m meridian.cli.check_models --config config/models.openai.yaml --role quick_draft --role quick_check

Run it after changing a provider, a model name or a key: a mistake shows up in seconds instead of
in the middle of a long run. Exit codes: 0 all answered, 1 some failed, 2 config problem.
"""

from __future__ import annotations

import argparse
import asyncio
import sys
import time
from collections.abc import Mapping, Sequence
from typing import Any, TextIO

from pydantic import BaseModel

from meridian.agents.a02_planner.schemas import RawClaimPlan, RawInvestigationPlan
from meridian.agents.a03_claim_extractor.schemas import ExtractedClaims
from meridian.agents.a04_reader.schemas import ReaderReply
from meridian.agents.a05_evidence_analyst.schemas import ContextReply, StanceReply
from meridian.agents.a06_provenance.schemas import RawAttributionReply
from meridian.agents.a08_numeric.schemas import RawNumericSpec
from meridian.agents.a10_verdict.schemas import RawVerdictJustification
from meridian.agents.a12_writer.schemas import RawGeneratedArticle
from meridian.agents.a13_neutrality.schemas import RawNeutralityReply
from meridian.agents.a14_citation_verifier.schemas import RawBorderlineReply
from meridian.agents.a17_summarizer.schemas import RawArticleSummary
from meridian.agents.a18_pitcher.schemas import RawPitch
from meridian.agents.a19_claim_grouper.schemas import RawClaimGroups
from meridian.core import BudgetGovernor, BudgetLimits, SystemClock, load_dotenv
from meridian.core.errors import ConfigError, MeridianError
from meridian.models import Message, build_router, load_models_config
from meridian.orchestration.quick_draft import RawQuickCheck, RawQuickDraft

PROMPT = (
    "This is a connection test, not a real task. Reply with JSON that matches the required schema, "
    "using short placeholder values and empty lists where they are allowed."
)


class Answer(BaseModel):
    capital: str


# role -> the reply type its agent asks for
SCHEMAS: dict[str, type[BaseModel]] = {
    "plan_investigation": RawInvestigationPlan,
    "plan_claim": RawClaimPlan,
    "claim_extract": ExtractedClaims,
    "reader_extract": ReaderReply,
    "evidence_stance": StanceReply,
    "evidence_context": ContextReply,
    "numeric_spec": RawNumericSpec,
    "verdict_justify": RawVerdictJustification,
    "attribution_extract": RawAttributionReply,
    "write_news": RawGeneratedArticle,
    "neutrality_audit": RawNeutralityReply,
    "citation_borderline": RawBorderlineReply,
    "summarize_article": RawArticleSummary,
    "claim_group": RawClaimGroups,
    "pitch_news": RawPitch,
    "quick_draft": RawQuickDraft,
    "quick_check": RawQuickCheck,
}


async def _check(bundle: Any, roles: Sequence[str], out: TextIO) -> int:
    failed = 0
    for role in roles:
        governor = BudgetGovernor(
            BudgetLimits(5, 100_000, 1, 1, 600), name="check", clock=SystemClock()
        )
        started = time.perf_counter()
        schema = SCHEMAS.get(role, Answer)
        try:
            result = await bundle.router.complete(
                role, [Message("user", PROMPT)], schema, governor, max_tokens=800
            )
        except MeridianError as exc:
            failed += 1
            print(f"  FAILED  {role}: {exc}", file=out)
            continue
        print(
            f"  ok      {role}: {result.model.key} accepted the {schema.__name__} schema "
            f"in {time.perf_counter() - started:.1f}s",
            file=out,
        )
    return 1 if failed else 0


def main(
    argv: Sequence[str] | None = None,
    *,
    transport: Any | None = None,
    environ: Mapping[str, str] | None = None,
    out: TextIO | None = None,
) -> int:
    load_dotenv()  # keys from a .env file, if there is one
    stream = out if out is not None else sys.stdout
    parser = argparse.ArgumentParser(prog="check_models", description=__doc__.split("\n")[0])
    parser.add_argument("--config", default="config/models.yaml")
    parser.add_argument("--role", action="append", help="Only check this role. May be repeated.")
    args = parser.parse_args(argv)
    try:
        config = load_models_config(args.config)
        roles = list(dict.fromkeys(args.role or sorted(config.roles)))
        for role in roles:
            if role not in config.roles:
                raise ConfigError(f"unknown role: {role}")
        bundle = build_router(config, environ=environ, transport=transport)
    except ConfigError as exc:
        print(f"Configuration problem: {exc}", file=stream)
        return 2

    async def go() -> int:
        try:
            return await _check(bundle, roles, stream)
        finally:
            await bundle.aclose()

    return asyncio.run(go())


if __name__ == "__main__":
    raise SystemExit(main())
