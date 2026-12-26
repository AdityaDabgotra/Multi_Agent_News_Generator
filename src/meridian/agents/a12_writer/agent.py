"""A12 Story Writer: constrained prose strictly grounded in the verified claim ledger."""

from __future__ import annotations

import re
from typing import Literal
from uuid import UUID

from pydantic import ValidationError

from meridian.agents.a12_writer.schemas import (
    ArticleSentence,
    GeneratedArticle,
    LedgerEntry,
    RawGeneratedArticle,
    WriterInput,
    WriterOutput,
)
from meridian.agents.base import AgentContext, AgentOutput, BaseAgent
from meridian.evidence.numbers import ungrounded_numbers
from meridian.models import Message, RouterError
from meridian.prompting import data_text
from meridian.schemas import Label, Stance, Usage

WRITE_PROMPT = "write_news"

_SUPPORTED_LABELS = frozenset(
    {Label.STRONGLY_SUPPORTED, Label.SUPPORTED, Label.PARTIALLY_SUPPORTED}
)


def _supported_count(ledger: list[LedgerEntry]) -> int:
    return sum(1 for entry in ledger if entry.verification.label in _SUPPORTED_LABELS)


def _reporters(entry: LedgerEntry) -> str:
    """Who reported an unconfirmed claim; empty if nobody did or some source disputes it."""
    if entry.verification.label not in (Label.INSUFFICIENT_EVIDENCE, Label.UNVERIFIED):
        return ""
    if any(e.stance is Stance.REFUTES for e in entry.evidence):
        return ""
    names = dict.fromkeys(e.publisher for e in entry.evidence if e.stance is Stance.SUPPORTS)
    return ", ".join(list(names)[:3])


def _attributed(reporters: str, entry: LedgerEntry) -> str:
    # "unverified" means we could not look properly; do not imply that we looked and found nothing.
    note = (
        "This could not be fully checked."
        if entry.verification.label is Label.UNVERIFIED
        else "This has not been independently confirmed."
    )
    return f"According to {reporters}: {entry.claim.text.rstrip('.')}. {note}"


# Best supported first, so the fallback draft and its headline lead with what was confirmed.
_LEAD_ORDER = (Label.STRONGLY_SUPPORTED, Label.SUPPORTED, Label.PARTIALLY_SUPPORTED)


def _lead_rank(entry: LedgerEntry) -> int:
    label = entry.verification.label
    return _LEAD_ORDER.index(label) if label in _LEAD_ORDER else len(_LEAD_ORDER)


def _headline(text: str) -> str:
    """Cut at a word, never in the middle of one or of a phrase's last word."""
    if len(text) <= 120:
        return text
    return text[:117].rsplit(" ", 1)[0].rstrip(",;:") + "..."


def with_reported_claims(article: GeneratedArticle, ledger: list[LedgerEntry]) -> GeneratedArticle:
    """Add the single-source claims a model draft skipped or only alluded to.

    Code writes these sentences, so each names its source and keeps the claim's figures. A
    model note that merely says such claims are unconfirmed is replaced by them.
    """
    stated = [s for s in article.sentences if s.kind in ("claim", "attribution")]
    missing = [
        (entry, reporters)
        for entry in ledger
        if (reporters := _reporters(entry))
        and not any(
            entry.claim.claim_id in s.claim_ids and not ungrounded_numbers(entry.claim.text, s.text)
            for s in stated
        )
    ]
    if not missing:
        return article
    added = {entry.claim.claim_id for entry, _ in missing}
    sentences = [
        s
        for s in article.sentences
        if not (s.kind == "uncertainty_note" and set(s.claim_ids) <= added)
    ]
    sentences += [
        ArticleSentence(
            index=0,
            text=_attributed(reporters, entry),
            kind="attribution",
            claim_ids=[entry.claim.claim_id],
            evidence_ids=[e.evidence_id for e in entry.evidence if e.stance is Stance.SUPPORTS][:2],
        )
        for entry, reporters in missing
    ]
    return article.model_copy(
        update={"sentences": [s.model_copy(update={"index": i}) for i, s in enumerate(sentences)]}
    )


_WEEKDAY_BEFORE_DATE = re.compile(
    r"\b(?:Mon|Tues|Wednes|Thurs|Fri|Satur|Sun)day,?\s+"
    r"(?=(?:January|February|March|April|May|June|July|August|September|October|November|December)"
    r"\s+\d)"
)


_EDITOR_NOTES = ("Angle requested:", "Target length:")  # instructions, not unknowns


def _target_words(unknowns: list[str]) -> int:
    for note in unknowns:
        if found := re.match(r"Target length: (\d+)", note):
            return int(found[1])
    return 200


def _deterministic_article(inp: WriterInput, ctx: AgentContext) -> GeneratedArticle:
    sentences: list[ArticleSentence] = []
    unknowns = list(dict.fromkeys(u.strip()[:500] for u in inp.unknowns if u.strip()))
    headline_parts: list[str] = []
    unconfirmed = ""

    for entry in sorted(inp.ledger, key=_lead_rank):
        claim = entry.claim
        ver = entry.verification
        ev_ids = [
            e.evidence_id
            for e in entry.evidence
            if e.evidence_id in ver.key_evidence_ids or e.evidence_id in ver.refuting_evidence_ids
        ] or [e.evidence_id for e in entry.evidence[:2]]
        label = ver.label

        if label in (Label.STRONGLY_SUPPORTED, Label.SUPPORTED):
            text = claim.text
            kind: Literal["claim", "connective", "attribution", "uncertainty_note"] = "claim"
            if not headline_parts:
                headline_parts.append(claim.text.rstrip("."))
        elif label is Label.PARTIALLY_SUPPORTED:
            text = (
                f"Available evidence partially supports that "
                f"{claim.text[0].lower()}{claim.text[1:]}"
            )
            kind = "claim"
            if not headline_parts:
                headline_parts.append(f"Partial evidence on: {claim.text.rstrip('.')}")
        elif label is Label.MIXED_EVIDENCE:
            text = (
                f"Verified sources provide mixed evidence regarding whether "
                f"{claim.text.rstrip('.')}."
            )
            kind = "attribution"
        elif label is Label.CONTRADICTED:
            text = (
                f"It was claimed that {claim.text.rstrip('.')}, "
                "though verified evidence contradicts this."
            )
            kind = "attribution"
        elif reporters := _reporters(entry):
            text = _attributed(reporters, entry)
            kind = "attribution"
            unconfirmed = unconfirmed or claim.text.rstrip(".")
            unknowns.append(f"{claim.text} ({label.value})"[:500])
        else:
            text = (
                f"Evidence remains {label.value.replace('_', ' ')} for the claim: "
                f"{claim.text.rstrip('.')}."
            )
            kind = "uncertainty_note"
            unknowns.append(f"{claim.text} ({label.value})")

        for missing in ver.missing_information:
            if missing not in unknowns:
                unknowns.append(missing[:500])

        sentences.append(
            ArticleSentence(
                index=len(sentences),
                text=text,
                kind=kind,
                claim_ids=[claim.claim_id],
                evidence_ids=ev_ids,
            )
        )

    if not headline_parts and unconfirmed:
        headline = _headline(f"Reported, not yet confirmed: {unconfirmed}")
    elif not headline_parts:
        headline = f"{inp.genre.replace('_', ' ').title()}: Claim Summary"
    else:
        headline = _headline(headline_parts[0])

    return GeneratedArticle(
        article_id=ctx.new_id(),
        event_id=inp.event_id,
        version=inp.version,
        genre=inp.genre,
        headline=headline,
        sentences=sentences,
        unknowns=[u for u in dict.fromkeys(unknowns) if not u.startswith(_EDITOR_NOTES)][:20],
        status="draft",
        model_ids=[],
        prompt_versions={"writer": "deterministic"},
        created_at=ctx.clock.now(),
    )


def _normalize_llm_article(
    raw: RawGeneratedArticle,
    inp: WriterInput,
    ctx: AgentContext,
    model_id: str,
) -> GeneratedArticle | None:
    if not raw.headline.strip() or not raw.sentences:
        return None
    valid_claims = {e.claim.claim_id for e in inp.ledger}
    valid_evidence = {ev.evidence_id for e in inp.ledger for ev in e.evidence}
    sentences: list[ArticleSentence] = []
    for raw_s in raw.sentences:
        # Models often get the weekday wrong; the date alone says enough.
        text = _WEEKDAY_BEFORE_DATE.sub("", " ".join(raw_s.text.split()))
        if not text:
            continue
        c_ids: list[UUID] = []
        for s in raw_s.claim_ids:
            try:
                uid = UUID(s)
            except ValueError:
                continue
            if uid in valid_claims and uid not in c_ids:
                c_ids.append(uid)
        e_ids: list[UUID] = []
        for s in raw_s.evidence_ids:
            try:
                uid = UUID(s)
            except ValueError:
                continue
            if uid in valid_evidence and uid not in e_ids:
                e_ids.append(uid)
        if raw_s.kind == "claim" and not c_ids:
            return None
        sentences.append(
            ArticleSentence(
                index=len(sentences),
                text=text,
                kind=raw_s.kind,
                claim_ids=c_ids,
                evidence_ids=e_ids,
            )
        )
    if not sentences:
        return None
    unknowns = list(
        dict.fromkeys(
            " ".join(u.split())[:500] for u in [*inp.unknowns, *raw.unknowns] if u.strip()
        )
    )[:20]
    try:
        return GeneratedArticle(
            article_id=ctx.new_id(),
            event_id=inp.event_id,
            version=inp.version,
            genre=inp.genre,
            headline=" ".join(raw.headline.split())[:200],
            sentences=sentences,
            unknowns=[u for u in unknowns if not u.startswith(_EDITOR_NOTES)],
            status="draft",
            model_ids=[model_id],
            prompt_versions={"writer": "write_news@2"},
            created_at=ctx.clock.now(),
        )
    except ValidationError:
        return None


class StoryWriterAgent(BaseAgent[WriterInput, WriterOutput]):
    agent_id = "A12"
    agent_version = "0.1.0"
    quarantined = False

    async def run(self, inp: WriterInput, ctx: AgentContext) -> AgentOutput[WriterOutput]:
        supported = _supported_count(inp.ledger)
        if not inp.ledger or supported < inp.min_supported_claims:
            reason = (
                f"insufficient_verified_material: {supported} supported claim(s), "
                f"minimum {inp.min_supported_claims} required"
            )
            return AgentOutput(
                output=WriterOutput(refused=True, refusal_reason=reason),
                usage=Usage(),
                summary=f"Refused to draft {inp.genre}: {reason[:400]}",
            )

        if inp.deterministic_only or not ctx.router.has_role(WRITE_PROMPT):
            article = _deterministic_article(inp, ctx)
            return AgentOutput(
                output=WriterOutput(refused=False, article=article, writer_source="deterministic"),
                usage=Usage(),
                summary=(
                    f"Drafted {inp.genre} with {len(article.sentences)} sentence(s) "
                    "deterministically."
                ),
                output_refs={"article_ids": [article.article_id]},
            )

        ledger_rows = [
            {
                "claim_id": str(entry.claim.claim_id),
                "label": entry.verification.label.value,
                "impact": entry.claim.impact.value,
                "text": data_text(entry.claim.text, limit=400),
                "evidence": [
                    {
                        "id": str(ev.evidence_id),
                        "publisher": data_text(ev.publisher, limit=60),
                        "quote": data_text(ev.excerpt, limit=250),
                    }
                    for ev in entry.evidence[:4]
                ],
            }
            for entry in inp.ledger[: 20 if _target_words(inp.unknowns) <= 400 else 60]
        ]
        rendered = ctx.prompts.render(
            WRITE_PROMPT,
            genre=inp.genre,
            min_claims=inp.min_supported_claims,
            ledger=ledger_rows,
            unknowns=[data_text(u, limit=200) for u in inp.unknowns[:10]],
            feedback=[data_text(f, limit=200) for f in inp.revision_feedback[:10]],
        )
        warnings: list[str] = []
        usage = Usage()
        try:
            reply = await ctx.router.complete(
                rendered.model_role,
                [Message("system", rendered.system), Message("user", rendered.user)],
                RawGeneratedArticle,
                ctx.governor,
                max_tokens=max(2000, _target_words(inp.unknowns) * 10 + 3000),
            )
            usage = reply.usage
            if reply.repairs:
                warnings.append(f"write_news needed {reply.repairs} repair attempt(s)")
            norm_article = _normalize_llm_article(reply.value, inp, ctx, reply.model.model_id)
            if norm_article is not None:
                # Only rescue reported claims when the draft is nearly empty; otherwise the
                # writer's choice stands (every claim is still listed with its verdict).
                if sum(bool(s.claim_ids) for s in norm_article.sentences) < 3:
                    norm_article = with_reported_claims(norm_article, inp.ledger)
                return AgentOutput(
                    output=WriterOutput(
                        refused=False,
                        article=norm_article,
                        writer_source="llm",
                        writer_family=reply.model.family,
                        warnings=warnings,
                    ),
                    usage=usage,
                    summary=(
                        f"Drafted {inp.genre} with {len(norm_article.sentences)} "
                        "sentence(s) via LLM."
                    ),
                    warnings=warnings,
                    output_refs={"article_ids": [norm_article.article_id]},
                )
            warnings.append(
                "LLM draft failed ledger citation checks; fell back to deterministic draft"
            )
        except RouterError as exc:
            warnings.append(
                f"write_news failed ({exc.code.value}: {str(exc)[:200]}); used deterministic draft"
            )

        fallback = _deterministic_article(inp, ctx)
        return AgentOutput(
            output=WriterOutput(
                refused=False,
                article=fallback,
                writer_source="deterministic",
                warnings=warnings,
            ),
            usage=usage,
            summary=f"Drafted {inp.genre} with {len(fallback.sentences)} sentence(s) (fallback).",
            warnings=warnings,
            output_refs={"article_ids": [fallback.article_id]},
        )
