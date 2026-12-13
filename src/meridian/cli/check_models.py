"""Send one tiny request to the model of every role and report whether it answers.

    python -m meridian.cli.check_models --config config/models.gemini.yaml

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

from meridian.core import BudgetGovernor, BudgetLimits, SystemClock
from meridian.core.errors import ConfigError, MeridianError
from meridian.models import Message, build_router, load_models_config

PROMPT = 'Reply with JSON only: {"capital": "<the capital of France>"}'


class Answer(BaseModel):
    capital: str


async def _check(bundle: Any, roles: Sequence[str], out: TextIO) -> int:
    failed = 0
    for role in roles:
        governor = BudgetGovernor(
            BudgetLimits(5, 100_000, 1, 1, 600), name="check", clock=SystemClock()
        )
        started = time.perf_counter()
        try:
            result = await bundle.router.complete(
                role, [Message("user", PROMPT)], Answer, governor, max_tokens=300
            )
        except MeridianError as exc:
            failed += 1
            print(f"  FAILED  {role}: {exc}", file=out)
            continue
        print(
            f"  ok      {role}: {result.model.key} answered {result.value.capital!r} "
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
    stream = out if out is not None else sys.stdout
    parser = argparse.ArgumentParser(prog="check_models", description=__doc__.split("\n")[0])
    parser.add_argument("--config", default="config/models.yaml")
    args = parser.parse_args(argv)
    try:
        config = load_models_config(args.config)
        bundle = build_router(config, environ=environ, transport=transport)
    except ConfigError as exc:
        print(f"Configuration problem: {exc}", file=stream)
        return 2

    async def go() -> int:
        try:
            return await _check(bundle, sorted(config.roles), stream)
        finally:
            await bundle.aclose()

    return asyncio.run(go())


if __name__ == "__main__":
    raise SystemExit(main())
