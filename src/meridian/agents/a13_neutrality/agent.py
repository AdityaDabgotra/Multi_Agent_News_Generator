"""A13 Neutrality and Framing Auditor (rules + different-family LLM audit)."""

from __future__ import annotations

import json
import re
from typing import Literal

from meridian.agents.a13_neutrality.schemas import (
    NeutralityAuditInput,
    NeutralityAuditOutput,
    NeutralityIssue,
    RawNeutralityReply,
)
from meridian.agents.base import AgentContext, AgentOutput, BaseAgent
from meridian.models import Message, RouterError
from meridian.prompting import data_text
from meridian.schemas import FailureCode, Label, Usage

AUDIT_PROMPT = "neutrality_audit"

_LOADED_TERMS = (
    "undeniably",
    "undoubtedly",
    "obviously",
    "shocking",
    "shockingly",
    "catastrophic",
    "disastrous",
    "miraculous",
    "reckless",
    "scandalous",
    "proven beyond doubt",
    "completely debunked",
)
_LOADED_RE = re.compile(
    r"\b(" + "|".join(re.escape(term) for term in _LOADED_TERMS) + r")\b",
    re.IGNORECASE,
)
_SPECULATION_RE = re.compile(
    r"\b(will certainly|guaranteed to|inevitably|destined to)\b",
    re.IGNORECASE,
)


def _deterministic_issues(inp: NeutralityAuditInput) -> list[NeutralityIssue]:
    issues: list[NeutralityIssue] = []
    evidence_text = " ".join(ev.excerpt.lower() for entry in inp.ledger for ev in entry.evidence)
    labels_by_claim = {entry.claim.claim_id: entry.verification.label for entry in inp.ledger}

    for m in _LOADED_RE.finditer(inp.article.headline):
        word = m.group(1)
        if word.lower() not in evidence_text:
            issues.append(
                NeutralityIssue(
                    sentence_index=-1,
                    kind="loaded_language",
                    severity="high",
                    message=f"Headline uses loaded certainty term {word!r} absent from evidence.",
                )
            )

    for s in inp.article.sentences:
        for m in _LOADED_RE.finditer(s.text):
            word = m.group(1)
            if word.lower() not in evidence_text:
                issues.append(
                    NeutralityIssue(
                        sentence_index=s.index,
                        kind="loaded_language",
                        severity="medium",
                        message=f"Sentence uses loaded term {word!r} not in quoted evidence.",
                    )
                )
        if s.kind == "claim" and _SPECULATION_RE.search(s.text):
            issues.append(
                NeutralityIssue(
                    sentence_index=s.index,
                    kind="speculation_as_fact",
                    severity="high",
                    message=(
                        "Sentence presents deterministic future speculation as a factual claim."
                    ),
                )
            )
        for cid in s.claim_ids:
            label = labels_by_claim.get(cid)
            if (
                label is Label.PARTIALLY_SUPPORTED
                and s.kind == "claim"
                and "partial" not in s.text.lower()
                and "limit" not in s.text.lower()
                and "some" not in s.text.lower()
            ):
                issues.append(
                    NeutralityIssue(
                        sentence_index=s.index,
                        kind="overclaiming_vs_label",
                        severity="medium",
                        message="Sentence omits scope limits for a partially_supported claim.",
                    )
                )
    return issues


class NeutralityAuditorAgent(BaseAgent[NeutralityAuditInput, NeutralityAuditOutput]):
    agent_id = "A13"
    agent_version = "0.1.0"
    quarantined = False

    async def run(
        self, inp: NeutralityAuditInput, ctx: AgentContext
    ) -> AgentOutput[NeutralityAuditOutput]:
        issues = _deterministic_issues(inp)
        warnings: list[str] = []
        usage = Usage()
        source: Literal["llm+rules", "rules_only"] = "rules_only"

        if not inp.deterministic_only and ctx.router.has_role(AUDIT_PROMPT):
            sentences_payload = [
                {"index": s.index, "kind": s.kind, "text": data_text(s.text, limit=300)}
                for s in inp.article.sentences[:30]
            ]
            labels_payload = [
                {
                    "claim_id": str(entry.claim.claim_id),
                    "label": entry.verification.label.value,
                    "text": data_text(entry.claim.text, limit=200),
                }
                for entry in inp.ledger[:20]
            ]
            rendered = ctx.prompts.render(
                AUDIT_PROMPT,
                headline=data_text(inp.article.headline, limit=200),
                sentences_json=json.dumps(sentences_payload),
                labels_json=json.dumps(labels_payload),
            )
            try:
                reply = await ctx.router.complete(
                    rendered.model_role,
                    [Message("system", rendered.system), Message("user", rendered.user)],
                    RawNeutralityReply,
                    ctx.governor,
                    max_tokens=900,
                    exclude_family=inp.writer_family,
                )
                usage = reply.usage
                source = "llm+rules"
                max_idx = len(inp.article.sentences) - 1
                for raw in reply.value.issues[:20]:
                    msg = " ".join(raw.message.split())[:200]
                    if not msg:
                        continue
                    idx = max(-1, min(max_idx, raw.sentence_index))
                    issues.append(
                        NeutralityIssue(
                            sentence_index=idx,
                            kind=raw.kind,
                            severity=raw.severity,
                            message=msg,
                            suggested_rewrite=(
                                " ".join(raw.suggested_rewrite.split())[:400]
                                if raw.suggested_rewrite
                                else None
                            ),
                        )
                    )
            except RouterError as exc:
                if exc.code is FailureCode.POLICY_BLOCKED:
                    warnings.append(
                        "neutrality_audit skipped LLM: no provider outside writer family"
                    )
                else:
                    warnings.append(
                        f"neutrality_audit failed ({exc.code.value}); used deterministic rules"
                    )

        high_count = sum(1 for i in issues if i.severity == "high")
        passed = high_count == 0
        return AgentOutput(
            output=NeutralityAuditOutput(
                passed=passed,
                issues=issues,
                high_severity_count=high_count,
                audit_source=source,
            ),
            usage=usage,
            summary=(
                f"Neutrality audit {'passed' if passed else 'flagged issues'} "
                f"({len(issues)} total, {high_count} high, {source})."
            ),
            warnings=warnings,
            output_refs={"article_ids": [inp.article.article_id]},
        )
