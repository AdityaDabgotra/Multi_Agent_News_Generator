"""Manual live check: run the model router and the A03 Claim Extractor against YOUR model.

    python -m meridian.cli.try_extractor ping
    python -m meridian.cli.try_extractor extract
    python -m meridian.cli.try_extractor extract --article my_article.txt --record golden.jsonl

``ping`` sends one tiny structured request and reports latency and tokens per second, which is
what the model benchmark notes (docs/research/model_bench.md) need. ``extract`` runs the full
agent on an article (a built-in SYNTHETIC sample by default). ``--record`` appends every raw
model response to a JSONL file that tests can replay offline.
"""

from __future__ import annotations

import argparse
import asyncio
import json
import sys
import time
from collections.abc import Mapping, Sequence
from datetime import UTC, datetime
from pathlib import Path
from typing import Any, TextIO

from pydantic import BaseModel, ValidationError

from meridian.agents import AgentContext
from meridian.agents.a03_claim_extractor import (
    PROMPTS_DIR,
    ClaimExtractionInput,
    ClaimExtractorAgent,
)
from meridian.core import PROFILES, BudgetError, BudgetGovernor, SystemClock, load_dotenv, uuid7
from meridian.core.errors import ConfigError
from meridian.models import (
    CompletionRequest,
    Message,
    ModelAdapter,
    OllamaAdapter,
    OutputParseError,
    ProviderError,
    RecordingAdapter,
    RouterError,
    build_router,
    load_models_config,
    parse_structured,
)
from meridian.models.config import OllamaProvider
from meridian.prompting import PromptError, PromptRegistry
from meridian.schemas import AgentTask, BudgetSlice, FailureCode

# SYNTHETIC sample text written for this project. It describes no real event.
SAMPLE_ARTICLE = (
    "The Northern Reserve Bank raised its benchmark interest rate by 25 basis points on Tuesday, "
    "according to a statement from its monetary policy committee. Inflation reached 4.1 percent "
    "in October, the finance ministry said in a separate release. Several analysts believe the "
    "increase will hurt households with variable-rate mortgages. The bank's governor told "
    'reporters, "We acted decisively to protect price stability." The committee will meet again '
    "in December and is expected to hold rates steady."
)

HINTS: dict[FailureCode, str] = {
    FailureCode.PROVIDER_DOWN: (
        "The model server could not be reached or kept failing. For Ollama: start it "
        "(`ollama serve`, or open the Ollama app) and make sure the model is downloaded "
        "(`ollama pull <model>`; list models with `ollama list`)."
    ),
    FailureCode.TIMEOUT: (
        "The model did not answer in time. Local models on CPU are slow, and the first call loads "
        "the model into RAM. Raise `timeout_s` in config/models.yaml or try a smaller model."
    ),
    FailureCode.SCHEMA_INVALID: (
        "The model kept returning output that did not match the schema, even after repair "
        "attempts. Try a larger model, `think: false` (if it prints reasoning), or json_mode: json."
    ),
    FailureCode.INTERNAL: (
        "Configuration or request problem (for example the model name does not exist). "
        "Check config/models.yaml and the message above."
    ),
}


THINKING_HINT = (
    "The model returned no usable JSON. Reasoning ('thinking') models such as Qwen3 can spend the "
    "whole token budget thinking and leave the answer empty. Set `think: false` for this provider "
    "in config/models.yaml, or run `python -m meridian.cli.try_extractor diagnose` to test which "
    "settings work with your model."
)


class Pong(BaseModel):
    ok: bool


def _build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="meridian.cli.try_extractor", description=__doc__)
    sub = parser.add_subparsers(dest="command", required=True)
    for name, help_text in (
        ("ping", "tiny structured request; latency and tokens/s"),
        ("extract", "run the Claim Extractor on an article"),
        ("diagnose", "Ollama only: test which settings (json mode, think) work with your model"),
    ):
        cmd = sub.add_parser(name, help=help_text)
        cmd.add_argument("--config", default="config/models.yaml")
        cmd.add_argument("--profile", default="standard", choices=sorted(PROFILES))
        cmd.add_argument("--record", help="append raw model responses to this JSONL file")
        cmd.add_argument("--role", default="claim_extract")
    sub.choices["diagnose"].add_argument(
        "--quick", action="store_true", help="test only two settings instead of four"
    )
    extract = sub.choices["extract"]
    extract.add_argument("--article", help="UTF-8 text file (default: built-in synthetic sample)")
    extract.add_argument("--max-claims", type=int, default=10)
    extract.add_argument(
        "--prompt-version",
        type=int,
        default=None,
        help="claim_extract prompt version to use (default: newest); e.g. 1 to compare with v1",
    )
    extract.add_argument("--json", action="store_true", help="also print claims as JSON")
    extract.add_argument(
        "--verbose", action="store_true", help="also list the claims that were dropped, and why"
    )
    return parser


def _print(out: TextIO, text: str = "") -> None:
    out.write(text + "\n")


def _failure(out: TextIO, code: FailureCode, message: str, last_output: str | None = None) -> int:
    _print(out, f"FAILED [{code.value}]: {message}")
    if code is FailureCode.SCHEMA_INVALID and last_output is not None:
        shown = last_output.strip()
        _print(out, f"Last model output (first {len(last_output)} chars): {shown!r}")
        if not shown or shown.lower().startswith("<think"):
            _print(out, f"Hint: {THINKING_HINT}")
            return 1
    hint = HINTS.get(code)
    if hint:
        _print(out, f"Hint: {hint}")
    return 1


async def _ping(args: argparse.Namespace, bundle: Any, out: TextIO) -> int:
    governor = BudgetGovernor(PROFILES[args.profile], name="ping")
    started = time.perf_counter()
    try:
        result = await bundle.router.complete(
            args.role,
            [
                Message("system", "Reply with JSON only."),
                Message("user", 'Return exactly this JSON object: {"ok": true}'),
            ],
            Pong,
            governor,
            max_tokens=512,
        )
    except RouterError as exc:
        return _failure(out, exc.code, str(exc), exc.last_output)
    except BudgetError as exc:
        return _failure(out, FailureCode.BUDGET_EXHAUSTED, str(exc))
    elapsed = time.perf_counter() - started
    usage = result.usage
    rate = usage.tokens_out / elapsed if elapsed > 0 else 0.0
    _print(out, f"OK  model={result.model.model_id} ({result.model.provider})")
    _print(out, f"    wall time {elapsed:.2f}s, tokens in/out {usage.tokens_in}/{usage.tokens_out}")
    _print(out, f"    ~{rate:.1f} output tokens/s (includes model load on the first call)")
    _print(
        out, f"    repairs={result.repairs} failovers={result.failovers} calls={result.llm_calls}"
    )
    return 0


async def _extract(args: argparse.Namespace, bundle: Any, out: TextIO) -> int:
    if args.article:
        try:
            article = Path(args.article).read_text(encoding="utf-8")
        except OSError as exc:
            _print(out, f"Cannot read article file: {exc}")
            return 2
        source = args.article
    else:
        article, source = SAMPLE_ARTICLE, "built-in synthetic sample"
    clock = SystemClock()
    ctx = AgentContext(
        router=bundle.router,
        prompts=PromptRegistry(PROMPTS_DIR),
        governor=BudgetGovernor(PROFILES[args.profile], name="extract", clock=clock),
        clock=clock,
    )
    try:
        prompt = ctx.prompts.get("claim_extract", args.prompt_version)
    except PromptError as exc:
        _print(out, f"Prompt problem: {exc}")
        return 2
    now = datetime.now(UTC)
    task = AgentTask(
        task_id=uuid7(),
        investigation_id=uuid7(),
        agent_id="A03",
        agent_version=ClaimExtractorAgent.agent_version,
        prompt_version=prompt.prompt_id,
        objective="manual live check",
        budget=BudgetSlice(
            max_llm_calls=10, max_tokens=100_000, max_tool_calls=0, deadline=now, max_depth=1
        ),
        idempotency_key=f"manual-{uuid7()}",
        created_at=now,
    )
    inp = ClaimExtractionInput(
        article_id=uuid7(),
        article_text=article,
        article_date=now,
        max_claims=args.max_claims,
        prompt_version=args.prompt_version,
    )
    started = time.perf_counter()
    outcome = await ClaimExtractorAgent().execute(task, inp, ctx)
    elapsed = time.perf_counter() - started

    result = outcome.result
    if result.status == "failed" and result.error is not None:
        return _failure(out, result.error.code, result.error.message)
    if outcome.output is None:
        return _failure(out, FailureCode.INTERNAL, "The extractor returned no output.")
    _print(out, f"Article: {source} ({len(article)} characters)")
    _print(out, f"Prompt: {prompt.prompt_id}")
    _print(out, f"Result: {result.summary}")
    for number, claim in enumerate(outcome.output.claims, start=1):
        flag = "verifiable    " if claim.verifiable else "NOT verifiable"
        start, end = claim.original_span
        _print(
            out, f"{number:>2}. [{flag}] [{claim.claim_type.value}, impact={claim.impact.value}]"
        )
        _print(out, f"    claim: {claim.text}")
        _print(out, f"    quote: {article[start:end]!r}")
        if claim.non_verifiable_reason:
            _print(out, f"    reason: {claim.non_verifiable_reason}")
    if args.verbose and outcome.output.dropped_details:
        _print(out, "Dropped claims (model output that failed a check):")
        for item in outcome.output.dropped_details:
            _print(out, f"  - [{item.reason}] claim: {item.text!r}")
            _print(out, f"      model's quote: {item.quote!r}")
            if item.detail:
                _print(out, f"      {item.detail}")
    if args.verbose and outcome.output.reanchored_details:
        _print(out, "Re-anchored claims (the model's quote was not an exact copy):")
        for moved in outcome.output.reanchored_details:
            _print(out, f"  - claim: {moved.text!r}")
            _print(out, f"      model's quote: {moved.model_quote!r}")
            _print(out, f"      anchored to:   {moved.anchored_to!r}")
    for warning in result.warnings:
        _print(out, f"Warning: {warning}")
    usage = result.usage
    _print(
        out,
        f"Usage: calls={usage.llm_calls} tokens in/out={usage.tokens_in}/{usage.tokens_out} "
        f"models={usage.model_ids} wall={elapsed:.1f}s",
    )
    if args.json:
        payload = [c.model_dump(mode="json") for c in outcome.output.claims]
        _print(out, json.dumps(payload, indent=2, ensure_ascii=False))
    return 0


# (json_mode, think) combinations tried by `diagnose`, in order of preference.
_VARIANTS: list[tuple[str, bool | None]] = [
    ("schema", None),
    ("schema", False),
    ("json", False),
    ("off", False),
]


async def _diagnose(
    args: argparse.Namespace, config: Any, transport: Any | None, out: TextIO
) -> int:
    entry = config.roles[args.role][0]
    provider = config.providers[entry.provider]
    if not isinstance(provider, OllamaProvider):
        _print(
            out, "diagnose only supports Ollama providers (the first model of this role is not)."
        )
        return 2
    model = entry.model
    base = OllamaAdapter(provider.base_url, timeout_s=provider.timeout_s, transport=transport)
    try:
        _print(out, f"Checking Ollama at {provider.base_url} for model '{model}' ...")
        try:
            _print(out, f"  server version: {await base.server_version()}")
            names = await base.list_models()
        except ProviderError as exc:
            return _failure(out, FailureCode.PROVIDER_DOWN, str(exc))
        _print(out, f"  downloaded models: {', '.join(names) if names else '(none)'}")
        if model not in names and f"{model}:latest" not in names:
            _print(out, f"  WARNING: '{model}' is not downloaded. Run: ollama pull {model}")
            _print(out, "  (or change the model name in config/models.yaml to one listed above)")
            return 1
    finally:
        await base.aclose()

    variants = _VARIANTS[:2] if args.quick else _VARIANTS
    _print(out, f"Trying {len(variants)} settings; each is one real model call (can be slow).")
    working: list[tuple[str, bool | None, int]] = []
    for mode, think in variants:
        adapter = OllamaAdapter(
            provider.base_url,
            json_mode=mode,  # type: ignore[arg-type]
            num_ctx=provider.num_ctx,
            think=think,
            timeout_s=provider.timeout_s,
            transport=transport,
        )
        request = CompletionRequest(
            messages=(
                Message("system", "Reply with JSON only."),
                Message("user", 'Return exactly this JSON object: {"ok": true}'),
            ),
            model_id=model,
            max_tokens=512,
            json_schema=Pong.model_json_schema(),
        )
        label = f"json_mode={mode}, think={think}"
        try:
            response, elapsed_ms = await adapter.chat_raw(request)
        except ProviderError as exc:
            _print(out, f"- {label}: FAILED to call ({exc})")
            continue
        finally:
            await adapter.aclose()
        if response.status_code >= 400:
            _print(out, f"- {label}: HTTP {response.status_code}: {response.text[:200]!r}")
            continue
        try:
            message = response.json()["message"]
            content = str(message.get("content", ""))
            thinking = str(message.get("thinking") or "")
        except (ValueError, KeyError, AttributeError, TypeError):
            _print(out, f"- {label}: unreadable response: {response.text[:200]!r}")
            continue
        try:
            parse_structured(content, Pong)
            valid = True
        except (OutputParseError, ValidationError):
            valid = False
        _print(
            out,
            f"- {label}: {elapsed_ms / 1000:.1f}s, content={content.strip()[:150]!r}"
            f"{', thinking=' + str(len(thinking)) + ' chars' if thinking else ''}"
            f" -> {'VALID' if valid else 'not valid'}",
        )
        if valid:
            working.append((mode, think, elapsed_ms))

    if not working:
        _print(
            out,
            "No setting produced valid JSON. Try a larger or different model, update Ollama, "
            "or send this output to the project assistant.",
        )
        return 1
    # Prefer the FASTEST valid setting; among settings within 25% (+0.5 s) of the fastest, keep the
    # order of preference (schema before json before off, default think before think=False).
    fastest = min(ms for _, _, ms in working)
    close = [(m, t) for m, t, ms in working if ms <= fastest * 1.25 + 500]
    mode, think = close[0]
    slowest_valid = max(ms for _, _, ms in working)
    if slowest_valid > fastest * 2 + 1000:
        _print(
            out,
            f"Note: valid settings differ a lot in speed ({fastest / 1000:.1f}s to "
            f"{slowest_valid / 1000:.1f}s); the recommendation below is the fast one.",
        )
    _print(out, "Recommended settings for this provider in config/models.yaml:")
    _print(out, f"    json_mode: {mode}")
    if think is not None:
        _print(out, f"    think: {str(think).lower()}")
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
        sys.stdout.reconfigure(encoding="utf-8")  # Windows consoles default to a legacy codepage
    args = _build_parser().parse_args(argv)

    try:
        config = load_models_config(args.config)
        if args.role not in config.roles:
            raise ConfigError(f"role '{args.role}' is not defined in {args.config}")
        record = Path(args.record) if args.record else None

        def wrap(_name: str, adapter: ModelAdapter) -> ModelAdapter:
            return RecordingAdapter(adapter, record) if record else adapter

        bundle = build_router(config, environ=environ, transport=transport, wrap=wrap)
    except ConfigError as exc:
        _print(stream, f"Configuration problem: {exc}")
        return 2

    async def run() -> int:
        try:
            if args.command == "diagnose":
                return await _diagnose(args, config, transport, stream)
            if args.command == "ping":
                return await _ping(args, bundle, stream)
            return await _extract(args, bundle, stream)
        finally:
            await bundle.aclose()

    return asyncio.run(run())


if __name__ == "__main__":
    raise SystemExit(main())
