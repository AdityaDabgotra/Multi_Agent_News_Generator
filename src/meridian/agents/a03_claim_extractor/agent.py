"""A03 Claim Extractor (quarantined: reads untrusted article text, has NO tools).

Pipeline: render prompt (article wrapped as untrusted data in the USER part only) -> router
(structured output with repair) -> deterministic post-checks. The post-checks are the point:
the model's output is never trusted. A claim survives only if its ``original_quote`` appears in
the article (exactly, or anchored to one real sentence; invented claims are dropped), every digit
number in its text also appears in that quoted span (distorted figures are dropped), complete
dates in its text are real and agree with any weekday next to them, its text has a sane length,
and it is not a duplicate.
"""

from __future__ import annotations

from collections import Counter
from datetime import UTC, datetime

from pydantic import ValidationError

from meridian.agents.a03_claim_extractor.impact import assess_impact
from meridian.agents.a03_claim_extractor.schemas import (
    ClaimExtractionInput,
    ClaimExtractionOutput,
    DroppedClaim,
    ExtractedClaims,
    RawClaim,
    ReanchoredClaim,
)
from meridian.agents.base import AgentContext, AgentOutput, BaseAgent
from meridian.evidence import anchor_to_sentence, date_problems, locate_quote, ungrounded_numbers
from meridian.models import Message
from meridian.schemas import Claim

PROMPT_NAME = "claim_extract"
MIN_TEXT, MAX_TEXT = 10, 600
DETAIL_LIMIT = 200  # characters of a dropped/re-anchored claim kept for debugging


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
    agent_version = "0.3.0"
    quarantined = True

    async def run(
        self, inp: ClaimExtractionInput, ctx: AgentContext
    ) -> AgentOutput[ClaimExtractionOutput]:
        rendered = ctx.prompts.render(
            PROMPT_NAME,
            version=inp.prompt_version,
            article=inp.article_text,
            article_id=str(inp.article_id),
            source_url=inp.source_url,
            article_date=inp.article_date.date().isoformat(),
            max_claims=inp.max_claims,
            focus=inp.focus,
        )
        result = await ctx.router.complete(
            rendered.model_role,
            [Message("system", rendered.system), Message("user", rendered.user)],
            ExtractedClaims,
            ctx.governor,
            max_tokens=3000,
        )
        claims, dropped, details, anchored = self._postprocess(result.value, inp, ctx)
        reanchored = len(anchored)
        non_verifiable = sum(1 for c in claims if not c.verifiable)
        warnings = [f"dropped {n} claim(s): {reason}" for reason, n in sorted(dropped.items())]
        if reanchored:
            warnings.append(
                f"{reanchored} claim(s) had a quote that was not an exact copy and were anchored "
                "to the closest article sentence"
            )
        if result.repairs:
            warnings.append(f"model output needed {result.repairs} repair attempt(s)")
        return AgentOutput(
            output=ClaimExtractionOutput(
                claims=claims,
                dropped=dict(dropped),
                dropped_details=details,
                reanchored=reanchored,
                reanchored_details=anchored,
            ),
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
    ) -> tuple[list[Claim], Counter[str], list[DroppedClaim], list[ReanchoredClaim]]:
        dropped: Counter[str] = Counter()
        details: list[DroppedClaim] = []
        seen: set[str] = set()
        # (raw claim, normalized text, span in article, was the quote re-anchored?)
        accepted: list[tuple[RawClaim, str, tuple[int, int], bool]] = []

        def drop(reason: str, raw: RawClaim, text: str, detail: str = "") -> None:
            dropped[reason] += 1
            details.append(
                DroppedClaim(
                    reason=reason,
                    text=text[:DETAIL_LIMIT],
                    quote=raw.original_quote[:DETAIL_LIMIT],
                    detail=detail[:DETAIL_LIMIT],
                )
            )

        for raw in extracted.claims:
            text = " ".join(raw.text.split())
            if not MIN_TEXT <= len(text) <= MAX_TEXT:
                drop("invalid_length", raw, text)
                continue
            key = text.casefold()
            if key in seen:
                drop("duplicate", raw, text)
                continue
            span = locate_quote(inp.article_text, raw.original_quote)
            anchored = False
            if span is None:
                # Not an exact copy (small models paraphrase). Accept only if nearly all of the
                # quote's words sit in ONE real article sentence; anchor the claim to it.
                span = anchor_to_sentence(inp.article_text, raw.original_quote)
                if span is None:
                    drop("quote_not_in_article", raw, text)
                    continue
                anchored = True
            # Every digit number in the claim must occur in the quoted span (dates excepted).
            bad_numbers = ungrounded_numbers(text, inp.article_text[span[0] : span[1]])
            if bad_numbers:
                drop(
                    "number_not_in_quote",
                    raw,
                    text,
                    "numbers not found in the quoted text: " + ", ".join(bad_numbers),
                )
                continue
            # Complete dates must exist and match any weekday written next to them (the source's
            # own inconsistencies are exempt).
            date_issues = date_problems(text, inp.article_text[span[0] : span[1]])
            if date_issues:
                drop("date_inconsistent", raw, text, "; ".join(date_issues))
                continue
            seen.add(key)
            accepted.append((raw, text, span, anchored))

        if len(accepted) > inp.max_claims:
            for raw, text, _span, _anchored in accepted[inp.max_claims :]:
                drop("over_limit", raw, text)
            accepted = accepted[: inp.max_claims]

        reanchored = [
            ReanchoredClaim(
                text=text[:DETAIL_LIMIT],
                model_quote=raw.original_quote[:DETAIL_LIMIT],
                anchored_to=inp.article_text[span[0] : span[1]][:DETAIL_LIMIT],
            )
            for raw, text, span, anchored in accepted
            if anchored
        ]

        claims: list[Claim] = []
        for raw, text, span, _anchored in accepted:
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
                        impact=assess_impact(raw.claim_type, text, policy=inp.impact_policy),
                        reference_period=(start, end),
                    )
                )
            except ValidationError:
                dropped["invalid_claim"] += 1
        return claims, +dropped, details, reanchored  # unary + removes zero counts
