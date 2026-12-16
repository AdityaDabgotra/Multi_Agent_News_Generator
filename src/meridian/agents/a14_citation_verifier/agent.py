"""A14 Citation Integrity Verifier (deterministic checks + different-family borderline judge)."""

from __future__ import annotations

import re

from meridian.agents.a14_citation_verifier.schemas import (
    CitationFailReason,
    CitationVerifyInput,
    CitationVerifyOutput,
    RawBorderlineReply,
    SentenceCitationCheck,
)
from meridian.agents.base import AgentContext, AgentOutput, BaseAgent
from meridian.evidence.numbers import ungrounded_numbers
from meridian.evidence.quotes import locate_quote
from meridian.models import Message, RouterError
from meridian.prompting import data_text
from meridian.schemas import FailureCode, Label, Usage

BORDERLINE_PROMPT = "citation_borderline"
_QUOTED_RE = re.compile(r'"([^"]{4,})"|\u201c([^\u201d]{4,})\u201d')
_NON_SUPPORT_QUALIFIERS = re.compile(
    r"\b(claimed|alleged|contradict|refut|unverified|insufficient|"
    r"outdated|disputed|according to|unconfirmed)\b",
    re.IGNORECASE,
)
_MIXED_QUALIFIERS = re.compile(
    r"\b(mixed|disputed|conflicting|while|however|though|some sources|on the other hand)\b",
    re.IGNORECASE,
)
_WORD_RE = re.compile(r"[a-z0-9]+", re.IGNORECASE)


def _overlap_ratio(sentence: str, combined_evidence: str) -> float:
    s_words = {w.lower() for w in _WORD_RE.findall(sentence) if len(w) >= 4}
    if not s_words:
        return 1.0
    e_words = {w.lower() for w in _WORD_RE.findall(combined_evidence) if len(w) >= 4}
    return len(s_words & e_words) / len(s_words)


class CitationVerifierAgent(BaseAgent[CitationVerifyInput, CitationVerifyOutput]):
    agent_id = "A14"
    agent_version = "0.1.0"
    quarantined = False

    async def run(
        self, inp: CitationVerifyInput, ctx: AgentContext
    ) -> AgentOutput[CitationVerifyOutput]:
        claims_by_id = {entry.claim.claim_id: entry for entry in inp.ledger}
        evidence_by_id = {ev.evidence_id: ev for entry in inp.ledger for ev in entry.evidence}

        checks: list[SentenceCitationCheck] = []
        blocking: list[str] = []
        failed_indices: list[int] = []
        warnings: list[str] = []
        usage = Usage()

        for sentence in inp.article.sentences:
            reasons: list[CitationFailReason] = []
            details: list[str] = []

            if sentence.kind == "claim" and not sentence.claim_ids:
                reasons.append("missing_claim_ids")
                details.append("claim sentence has no claim_ids")

            unknown_claims = [cid for cid in sentence.claim_ids if cid not in claims_by_id]
            if unknown_claims:
                reasons.append("unknown_claim_id")
                details.append(f"unknown claim_ids: {unknown_claims}")

            if sentence.kind == "claim" and not sentence.evidence_ids:
                reasons.append("missing_evidence_ids")
                details.append("claim sentence has no evidence_ids")

            cited_evidence = []
            for eid in sentence.evidence_ids:
                ev = evidence_by_id.get(eid)
                if ev is None:
                    if "unknown_evidence_id" not in reasons:
                        reasons.append("unknown_evidence_id")
                    details.append(f"unknown evidence_id {eid}")
                    continue
                if ev.verification_status != "quote_verified":
                    if "unverified_evidence" not in reasons:
                        reasons.append("unverified_evidence")
                    details.append(f"evidence {eid} is {ev.verification_status}")
                cited_evidence.append(ev)

            combined_quotes = " ".join(ev.excerpt for ev in cited_evidence)
            combined_claims = " ".join(
                claims_by_id[cid].claim.text for cid in sentence.claim_ids if cid in claims_by_id
            )

            for match in _QUOTED_RE.finditer(sentence.text):
                quoted = match.group(1) or match.group(2)
                if not cited_evidence or not any(
                    locate_quote(ev.excerpt, quoted) is not None for ev in cited_evidence
                ):
                    if "fabricated_quote" not in reasons:
                        reasons.append("fabricated_quote")
                    details.append(
                        f"quoted text not found verbatim in cited evidence: {quoted[:80]!r}"
                    )

            if sentence.kind == "claim" and cited_evidence:
                bad_nums = ungrounded_numbers(sentence.text, f"{combined_quotes} {combined_claims}")
                if bad_nums:
                    reasons.append("number_mismatch")
                    details.append(f"ungrounded numbers in sentence: {', '.join(bad_nums)}")

            if sentence.kind == "claim":
                for cid in sentence.claim_ids:
                    entry = claims_by_id.get(cid)
                    if entry is None:
                        continue
                    label = entry.verification.label
                    if label in (
                        Label.CONTRADICTED,
                        Label.INSUFFICIENT_EVIDENCE,
                        Label.UNVERIFIED,
                        Label.OUTDATED_OR_MISLEADING_CONTEXT,
                    ) and not _NON_SUPPORT_QUALIFIERS.search(sentence.text):
                        if "label_incompatible" not in reasons:
                            reasons.append("label_incompatible")
                        details.append(f"sentence states {label.value} claim without qualification")
                    elif label is Label.MIXED_EVIDENCE and not _MIXED_QUALIFIERS.search(
                        sentence.text
                    ):
                        if "label_incompatible" not in reasons:
                            reasons.append("label_incompatible")
                        details.append("sentence states mixed_evidence claim one-sidedly")

            if (
                not reasons
                and sentence.kind == "claim"
                and cited_evidence
                and not inp.deterministic_only
                and ctx.router.has_role(BORDERLINE_PROMPT)
                and _overlap_ratio(sentence.text, f"{combined_quotes} {combined_claims}") < 0.5
            ):
                rendered = ctx.prompts.render(
                    BORDERLINE_PROMPT,
                    sentence=data_text(sentence.text, limit=400),
                    quote=data_text(combined_quotes, limit=600),
                )
                try:
                    reply = await ctx.router.complete(
                        rendered.model_role,
                        [Message("system", rendered.system), Message("user", rendered.user)],
                        RawBorderlineReply,
                        ctx.governor,
                        max_tokens=300,
                        exclude_family=inp.writer_family,
                    )
                    usage = usage.plus(reply.usage)
                    if reply.value.verdict != "supported":
                        reasons.append("borderline_not_supported")
                        details.append(
                            "; ".join(reply.value.differences[:3])
                            or f"borderline check returned {reply.value.verdict}"
                        )
                except RouterError as exc:
                    if exc.code is FailureCode.POLICY_BLOCKED:
                        warnings.append(
                            "citation_borderline skipped: no provider outside writer family"
                        )
                    else:
                        reasons.append("borderline_not_supported")
                        details.append(f"citation_borderline failed ({exc.code.value})")

            passed = not reasons
            if not passed:
                failed_indices.append(sentence.index)
                blocking.append(f"sentence {sentence.index}: {', '.join(reasons)}")
            checks.append(
                SentenceCitationCheck(
                    index=sentence.index,
                    passed=passed,
                    reasons=reasons,
                    detail="; ".join(details),
                )
            )

        all_passed = not failed_indices
        out = CitationVerifyOutput(
            passed=all_passed,
            sentence_checks=checks,
            blocking_failures=blocking,
            checked_claims=sum(1 for s in inp.article.sentences if s.kind == "claim"),
            failed_sentences=failed_indices,
        )
        return AgentOutput(
            output=out,
            usage=usage,
            summary=(
                f"Citation audit {'passed' if all_passed else 'failed'} "
                f"({len(checks) - len(failed_indices)}/{len(checks)} sentences passed)."
            ),
            warnings=warnings,
            output_refs={"article_ids": [inp.article.article_id]},
        )
