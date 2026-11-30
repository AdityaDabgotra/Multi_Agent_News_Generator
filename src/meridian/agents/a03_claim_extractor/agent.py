"""A03 Claim Extractor (quarantined: reads untrusted article text, has NO tools).

Pipeline: render prompt (article wrapped as untrusted data in the USER part only) -> router
(structured output with repair) -> deterministic post-checks. The post-checks are the point:
the model's output is never trusted. A claim survives only if its ``original_quote`` appears
verbatim in the article (so invented claims are dropped), its text has a sane length, and it is
not a duplicate.
"""

from __future__ import annotations

from collections import Counter
from datetime import UTC, datetime

from pydantic import ValidationError

from meridian.agents.a03_claim_extractor.impact import default_impact
from meridian.agents.a03_claim_extractor.schemas import (
    ClaimExtractionInput,
    ClaimExtractionOutput,
    ExtractedClaims,
    RawClaim,
)
from meridian.agents.base import AgentContext, AgentOutput, BaseAgent
from meridian.evidence import locate_quote
from meridian.models import Message
from meridian.schemas import Claim

PROMPT_NAME = "claim_extract"
MIN_TEXT, MAX_TEXT = 10, 600


def _parse_dt(value: str | None) -> datetime | None:
    if not value:
        return None
    try:
        parsed = datetime.fromisoformat(value.strip().replace("Z", "+00:00"))
    except ValueError:
        return None
    return parsed if parsed.tzinfo is not None else parsed.replace(tzinfo=UTC)


class ClaimExtractorAgent(BaseAgent[ClaimExtractionInput, ClaimExtractionOutput]):
    agent_id = "A03"
    agent_version = "0.1.0"
    quarantined = True

    async def run(
        self, inp: ClaimExtractionInput, ctx: AgentContext
    ) -> AgentOutput[ClaimExtractionOutput]:
        rendered = ctx.prompts.render(
            PROMPT_NAME,
            article=inp.article_text,
            article_id=str(inp.article_id),
            source_url=inp.source_url,
            article_date=inp.article_date.date().isoformat(),
            max_claims=inp.max_claims,
        )
        result = await ctx.router.complete(
            rendered.model_role,
            [Message("system", rendered.system), Message("user", rendered.user)],
            ExtractedClaims,
            ctx.governor,
            max_tokens=3000,
        )
        claims, dropped = self._postprocess(result.value, inp, ctx)
        non_verifiable = sum(1 for c in claims if not c.verifiable)
        warnings = [f"dropped {n} claim(s): {reason}" for reason, n in sorted(dropped.items())]
        if result.repairs:
            warnings.append(f"model output needed {result.repairs} repair attempt(s)")
        return AgentOutput(
            output=ClaimExtractionOutput(claims=claims, dropped=dict(dropped)),
            usage=result.usage,
            summary=(
                f"Extracted {len(claims)} claims ({non_verifiable} non-verifiable); "
                f"dropped {sum(dropped.values())}."
            ),
            warnings=warnings,
            output_refs={"claim_ids": [c.claim_id for c in claims]},
        )

    def _postprocess(
        self, extracted: ExtractedClaims, inp: ClaimExtractionInput, ctx: AgentContext
    ) -> tuple[list[Claim], Counter[str]]:
        dropped: Counter[str] = Counter()
        seen: set[str] = set()
        accepted: list[tuple[RawClaim, str, tuple[int, int]]] = []
        for raw in extracted.claims:
            text = " ".join(raw.text.split())
            if not MIN_TEXT <= len(text) <= MAX_TEXT:
                dropped["invalid_length"] += 1
                continue
            key = text.casefold()
            if key in seen:
                dropped["duplicate"] += 1
                continue
            span = locate_quote(inp.article_text, raw.original_quote)
            if span is None:
                dropped["quote_not_in_article"] += 1
                continue
            seen.add(key)
            accepted.append((raw, text, span))

        if len(accepted) > inp.max_claims:
            dropped["over_limit"] += len(accepted) - inp.max_claims
            accepted = accepted[: inp.max_claims]

        claims: list[Claim] = []
        for raw, text, span in accepted:
            start, end = _parse_dt(raw.reference_period_start), _parse_dt(raw.reference_period_end)
            if start and end and end < start:
                start = end = None
            reason = raw.non_verifiable_reason or (None if raw.verifiable else "not verifiable")
            try:
                claims.append(
                    Claim(
                        claim_id=ctx.new_id(),
                        article_id=inp.article_id,
                        text=text,
                        original_span=span,
                        claim_type=raw.claim_type,
                        check_worthiness=raw.check_worthiness,
                        verifiable=raw.verifiable,
                        non_verifiable_reason=reason,
                        needs_context=raw.needs_context,
                        impact=default_impact(raw.claim_type, text),
                        reference_period=(start, end),
                    )
                )
            except ValidationError:
                dropped["invalid_claim"] += 1
        return claims, +dropped  # unary + removes zero counts
