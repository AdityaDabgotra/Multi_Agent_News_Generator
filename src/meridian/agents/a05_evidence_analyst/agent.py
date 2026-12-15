"""A05 Evidence Analyst (quarantined: reads untrusted passages, has NO tools).

For each candidate passage: the model proposes a stance and a verbatim quote; code then
  1. requires the quote to occur verbatim INSIDE the passage (``locate_quote``) and records the
     document's own text at that span as the excerpt (never the model's copy);
  2. re-verifies the excerpt against the stored snapshot text with the strict ``verify_quote``;
  3. for supports/refutes, asks a second question with +/- 300 characters of surrounding text
     (negation, conditions, corrections); a stance that cannot be context-checked is not trusted;
  4. applies deterministic guards (``guards.py``) that can only weaken the stance or lower the
     claimed directness.
The model never sets a verdict label and never sees a tool.
"""

from __future__ import annotations

import re
from collections import Counter
from datetime import date

from meridian.agents.a04_reader import data_text as data_text
from meridian.agents.a05_evidence_analyst.guards import apply_guards, stance_from_facts
from meridian.agents.a05_evidence_analyst.schemas import (
    AnalyzedPassage,
    ContextReply,
    EvidenceAnalysisInput,
    EvidenceAnalysisOutput,
    FactCheck,
    PassageRef,
    StanceReply,
)
from meridian.agents.base import AgentContext, AgentOutput, BaseAgent
from meridian.evidence import locate_quote, verify_quote
from meridian.models import Message, RouterError
from meridian.schemas import (
    Claim,
    ConfidenceMeta,
    Evidence,
    FailureCode,
    Stance,
    Usage,
    VerificationStatus,
)

STANCE_PROMPT = "evidence_stance"
# Pinned on evidence (eval_stance, 2026-12-09, qwen3:4b, 12 cases x 2 repeats): @2 had 2 false
# supports, @1 had 8; @3 is still being diagnosed. Change only after a new comparison.
DEFAULT_STANCE_PROMPT_VERSION = 2
CONTEXT_PROMPT = "evidence_context_check"
DEBUG_LIMIT = 200
MAX_EXCERPT = 600
RECOVER_OVERLAP = 0.8  # share of the model quote's distinct words that must occur in the passage
RECOVER_MIN_WORDS = 4
_WORD = re.compile(r"\w+", re.UNICODE)


def _mostly_from(quote: str, passage: str) -> bool:
    """True if nearly all words of ``quote`` occur in ``passage`` (a corrupted copy of it)."""
    wanted = {w.casefold() for w in _WORD.findall(quote)}
    if len(wanted) < RECOVER_MIN_WORDS:
        return False
    present = {w.casefold() for w in _WORD.findall(passage)}
    return len(wanted & present) / len(wanted) >= RECOVER_OVERLAP


def _period(claim: Claim) -> str:
    start, end = claim.reference_period
    if start is None and end is None:
        return "not specified"
    return (
        f"{start.date().isoformat() if start else '?'} to {end.date().isoformat() if end else '?'}"
    )


def _parse_day(value: str | None) -> date | None:
    if not value:
        return None
    try:
        return date.fromisoformat(value.strip()[:10])
    except ValueError:
        return None


def _clip_list(items: list[str], count: int = 10, size: int = 200) -> list[str]:
    return [" ".join(i.split())[:size] for i in items[:count] if i.strip()]


class EvidenceAnalystAgent(BaseAgent[EvidenceAnalysisInput, EvidenceAnalysisOutput]):
    agent_id = "A05"
    agent_version = "0.1.0"
    quarantined = True

    async def run(
        self, inp: EvidenceAnalysisInput, ctx: AgentContext
    ) -> AgentOutput[EvidenceAnalysisOutput]:
        items: list[AnalyzedPassage] = []
        usage = Usage()
        for passage in inp.passages:
            item, spent = await self._analyze(passage, inp, ctx)
            items.append(item)
            usage = usage.plus(spent)
        counts: Counter[str] = Counter()
        for item in items:
            counts[item.outcome] += 1
            if item.reason:
                counts[item.reason] += 1
        evidence = [i.evidence for i in items if i.evidence is not None]
        invalid = counts.get("model_output_invalid", 0)
        warnings = [
            f"{n} passage(s) rejected: {r}"
            for r, n in sorted(counts.items())
            if r not in ("accepted", "irrelevant", "rejected") and n
        ]
        downgrades = sum(1 for i in items if i.notes)
        if downgrades:
            warnings.append(f"{downgrades} passage(s) were weakened by a check (see notes)")
        return AgentOutput(
            output=EvidenceAnalysisOutput(items=items, evidence=evidence, counts=dict(counts)),
            usage=usage,
            summary=(
                f"Analyzed {len(items)} passage(s): {counts['accepted']} evidence, "
                f"{counts['irrelevant']} irrelevant, {counts['rejected']} rejected."
            ),
            warnings=warnings,
            status="partial" if invalid else "ok",
            output_refs={"evidence_ids": [e.evidence_id for e in evidence]},
        )

    async def _analyze(
        self, ref: PassageRef, inp: EvidenceAnalysisInput, ctx: AgentContext
    ) -> tuple[AnalyzedPassage, Usage]:
        text, snapshot = inp.text, inp.snapshot
        passage_text = text[ref.start : ref.end]
        usage = Usage()
        base = {"start": ref.start, "end": ref.end}
        source = snapshot.final_url
        passage_id = f"{snapshot.snapshot_id}:{ref.start}-{ref.end}"

        rendered = ctx.prompts.render(
            STANCE_PROMPT,
            version=inp.stance_prompt_version or DEFAULT_STANCE_PROMPT_VERSION,
            claim=data_text(inp.claim.text),
            period=_period(inp.claim),
            passage=passage_text,
            passage_id=passage_id,
            source_url=source,
        )
        try:
            result = await ctx.router.complete(
                rendered.model_role,
                [Message("system", rendered.system), Message("user", rendered.user)],
                StanceReply,
                ctx.governor,
                max_tokens=900,
            )
        except RouterError as exc:
            if exc.code is FailureCode.SCHEMA_INVALID:
                return self._rejected(base, "model_output_invalid"), usage
            raise
        usage = usage.plus(result.usage)
        reply = result.value
        model_quote = reply.quote[:DEBUG_LIMIT]
        notes: list[str] = []
        # With a fact checklist (evidence_stance@3) the stance is derived by code from it.
        said = reply.stance
        derived = stance_from_facts(reply.facts)
        passed_over = derived is Stance.REFUTES and said in (Stance.CONTEXT, Stance.IRRELEVANT)
        if passed_over:
            # The checklist may correct "supports", but never turns "background" into a
            # refutation: with a stronger model that produced refutations out of nothing.
            notes.append(
                "a checklist fact was marked contradicted, but the model itself said "
                f"{said.value}; not counted as a refutation"
            )
        elif derived is not None:
            counts_by_status = Counter(f.status for f in reply.facts)
            if derived is not said:
                notes.append(
                    f"stance {derived.value} derived from the fact checklist "
                    f"(found {counts_by_status['found']}, contradicted "
                    f"{counts_by_status['contradicted']}, absent {counts_by_status['absent']}); "
                    f"the model had said {said.value}"
                )
            said = derived
        facts = [f.model_copy() for f in reply.facts]

        if said is Stance.IRRELEVANT:
            return (
                AnalyzedPassage(
                    **base,
                    outcome="irrelevant",
                    model_stance=said,
                    facts=facts,
                    notes=notes,
                    model_quote=model_quote,
                ),
                usage,
            )

        # (1) the quote must be verbatim text of the passage; the excerpt is the document's own.
        span = locate_quote(passage_text, reply.quote) if reply.quote.strip() else None
        short = len(passage_text) <= MAX_EXCERPT
        if span is None and short and not reply.quote.strip() and facts:
            # evidence_stance@3 justifies its stance with the fact checklist; a missing quote then
            # only means the model did not copy a span. The passage is verbatim page text.
            span = (0, len(passage_text))
            notes.append("the model gave no quote; the whole passage is the excerpt")
        elif span is None and short and _mostly_from(reply.quote, passage_text):
            # Small models corrupt a character or two when copying (real runs: "Eisenk:" for
            # "Eisenkot", "2:25" for "25"). The passage itself IS verbatim page text, so the whole
            # passage becomes the excerpt; nothing the model wrote is stored.
            span = (0, len(passage_text))
            notes.append(
                "the model's quote was not an exact copy; the whole passage is the excerpt"
            )
        if span is None:
            return self._rejected(base, "quote_not_in_passage", said, model_quote, facts), usage
        start, end = ref.start + span[0], ref.start + span[1]
        excerpt = text[start:end]
        if len(excerpt) > MAX_EXCERPT:
            return self._rejected(base, "quote_too_long", said, model_quote, facts), usage
        # (2) strict re-verification against the stored text at the recorded offsets.
        if not verify_quote(text, excerpt, start, end).ok:  # defence in depth; true by construction
            return self._rejected(
                base, "quote_verification_failed", said, model_quote, facts
            ), usage

        stance: Stance = said
        checked = False
        # (3) context check for the two stances that move a verdict.
        if inp.check_context and stance in (Stance.SUPPORTS, Stance.REFUTES):
            window_start = max(0, start - inp.context_window_chars)
            window_end = min(len(text), end + inp.context_window_chars)
            ctx_prompt = ctx.prompts.render(
                CONTEXT_PROMPT,
                version=inp.context_prompt_version,
                claim=data_text(inp.claim.text),
                stance=stance.value,
                quote=excerpt,
                quote_id=f"{passage_id}:quote",
                context_window=text[window_start:window_end],
                passage_id=passage_id,
                source_url=source,
            )
            try:
                checked_result = await ctx.router.complete(
                    ctx_prompt.model_role,
                    [Message("system", ctx_prompt.system), Message("user", ctx_prompt.user)],
                    ContextReply,
                    ctx.governor,
                    max_tokens=500,
                )
            except RouterError as exc:
                if exc.code is not FailureCode.SCHEMA_INVALID:
                    raise
                stance = Stance.CONTEXT
                notes.append(f"stance {said.value} lowered to context: the context check failed")
            else:
                usage = usage.plus(checked_result.usage)
                checked = True
                answer = checked_result.value
                if not answer.addresses_claim:
                    notes.append(
                        f"stance {stance.value} lowered to context: the quote does not address "
                        "the claimed matter directly"
                    )
                    stance = Stance.CONTEXT
                elif answer.changes_meaning and answer.revised_stance is not stance:
                    notes.append(
                        f"context check changed the stance from {stance.value} to "
                        f"{answer.revised_stance.value}: {' '.join(answer.reason.split())[:200]}"
                    )
                    stance = answer.revised_stance
        if stance is Stance.IRRELEVANT:
            return (
                AnalyzedPassage(
                    **base,
                    outcome="irrelevant",
                    model_stance=said,
                    facts=facts,
                    final_stance=stance,
                    context_checked=checked,
                    notes=notes,
                    model_quote=model_quote,
                ),
                usage,
            )
        # (4) deterministic guards: they only weaken.
        guarded = apply_guards(
            stance,
            claim_text=inp.claim.text,
            quote=excerpt,
            directness=reply.directness,
            source_type=inp.source_type,
            published_on=snapshot.published_at.date() if snapshot.published_at else None,
            page_text=inp.text,
        )
        notes.extend(guarded.notes)
        evidence = Evidence(
            evidence_id=ctx.new_id(),
            claim_ids=[inp.claim.claim_id],
            source_id=inp.source_id,
            article_id=inp.article_id,
            url=snapshot.final_url,
            publisher=inp.publisher,
            author=snapshot.author,
            published_at=snapshot.published_at,
            retrieved_at=snapshot.retrieved_at,
            snapshot_ref=snapshot.text_ref,
            snapshot_sha256=snapshot.text_sha256,
            excerpt=excerpt,
            excerpt_char_start=start,
            excerpt_char_end=end,
            evidence_type=inp.source_type,
            directness=guarded.directness,
            stance=guarded.stance,
            stance_confidence=ConfidenceMeta(
                kind="rule_derived",
                value=None,
                note="no calibrator yet: the stance is the model's judgement after code checks",
            ),
            extraction_method="llm_quarantined",
            verification_status=VerificationStatus.QUOTE_VERIFIED,
        )
        return (
            AnalyzedPassage(
                **base,
                outcome="accepted",
                model_stance=said,
                facts=facts,
                final_stance=guarded.stance,
                context_checked=checked,
                evidence=evidence,
                attributed_to=(" ".join(reply.attributed_to.split())[:200] or None)
                if reply.attributed_to
                else None,
                event_date=_parse_day(reply.event_date),
                scope_differences=_clip_list(reply.scope_differences),
                notes=notes,
                model_quote=model_quote,
            ),
            usage,
        )

    @staticmethod
    def _rejected(
        base: dict[str, int],
        reason: str,
        stance: Stance | None = None,
        model_quote: str = "",
        facts: list[FactCheck] | None = None,
    ) -> AnalyzedPassage:
        return AnalyzedPassage(
            **base,
            outcome="rejected",
            reason=reason,
            model_stance=stance,
            facts=facts or [],
            model_quote=model_quote,
        )
