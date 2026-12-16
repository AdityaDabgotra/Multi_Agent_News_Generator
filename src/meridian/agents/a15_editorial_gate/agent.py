"""A15 Editorial Gate: deterministic release policy and human-in-the-loop packet builder."""

from __future__ import annotations

from meridian.agents.a15_editorial_gate.schemas import (
    EditorialGateInput,
    EditorialGateOutput,
    GateDecision,
    GateRecord,
    HumanDecision,
    ReviewerPacket,
)
from meridian.agents.base import AgentContext, AgentOutput, BaseAgent
from meridian.core.ids import uuid7
from meridian.schemas import Impact, Usage


def evaluate_release_gate(
    inp: EditorialGateInput,
    *,
    packet_id: object = None,
    now: object = None,
) -> GateRecord:
    """Apply deterministic editorial release policy (blueprint A15)."""
    from datetime import UTC, datetime
    from uuid import UUID

    ts = now if isinstance(now, datetime) else datetime.now(UTC)
    pid = packet_id if isinstance(packet_id, UUID) else uuid7()

    reasons: list[str] = []
    revision_instructions: list[str] = []
    article = inp.article

    if not inp.citation_audit.passed:
        reasons.append("citation integrity checks failed")
        revision_instructions.extend(inp.citation_audit.blocking_failures[:10])

    if inp.neutrality_audit is None:
        if inp.require_neutrality_audit:
            reasons.append("neutrality audit was not completed")
    elif inp.neutrality_audit.high_severity_count > inp.max_high_neutrality_issues:
        reasons.append(
            "neutrality audit found "
            f"{inp.neutrality_audit.high_severity_count} high-severity issue(s)"
        )
        revision_instructions.extend(
            f"sentence {i.sentence_index}: {i.message}"
            for i in inp.neutrality_audit.issues
            if i.severity == "high"
        )

    if reasons:
        if inp.revision_count < inp.max_revisions:
            decision: GateDecision = "revise"
            updated_article = article.model_copy(update={"status": "draft"})
        else:
            decision = "rejected"
            updated_article = article.model_copy(update={"status": "retracted"})
        return GateRecord(
            decision=decision,
            article=updated_article,
            reasons=reasons,
            revision_instructions=revision_instructions,
        )

    high_impact_ids = [
        entry.claim.claim_id for entry in inp.ledger if entry.claim.impact is Impact.HIGH
    ]
    human_reasons: list[str] = []
    if inp.publish_requires_human:
        human_reasons.append("publish_requires_human policy is enabled")
    if high_impact_ids:
        human_reasons.append(f"{len(high_impact_ids)} HIGH-impact claim(s) require human sign-off")
    if inp.mentions_private_person:
        human_reasons.append("mentions named private individual (defamation-risk policy)")

    evidence_urls = list(dict.fromkeys(ev.url for entry in inp.ledger for ev in entry.evidence))
    neutrality_issues = inp.neutrality_audit.issues if inp.neutrality_audit else []

    if human_reasons:
        updated_article = article.model_copy(update={"status": "pending_human"})
        packet = ReviewerPacket(
            packet_id=pid,
            article_id=article.article_id,
            version=article.version,
            headline=article.headline,
            reasons_for_review=human_reasons,
            citation_failures=inp.citation_audit.blocking_failures,
            neutrality_issues=neutrality_issues,
            evidence_urls=evidence_urls,
            high_impact_claim_ids=high_impact_ids,
            summary=(
                f"Draft v{article.version} ({article.genre}): {len(article.sentences)} sentences, "
                f"{len(inp.ledger)} claims; review required: {'; '.join(human_reasons)}."
            )[:500],
            created_at=ts,
        )
        return GateRecord(
            decision="pending_human",
            article=updated_article,
            packet=packet,
            reasons=human_reasons,
        )

    updated_article = article.model_copy(update={"status": "approved"})
    return GateRecord(
        decision="approved",
        article=updated_article,
        reasons=["all automated editorial checks passed"],
    )


def apply_human_decision(
    record: GateRecord,
    *,
    decision: HumanDecision,
    reviewer: str,
    note: str = "",
    at: object = None,
) -> GateRecord:
    """Resolve a pending_human GateRecord with an audited human decision."""
    from datetime import UTC, datetime

    if record.decision != "pending_human":
        raise ValueError(f"cannot apply human decision to gate in state {record.decision!r}")
    if not reviewer.strip():
        raise ValueError("reviewer identifier must be non-empty")
    ts = at if isinstance(at, datetime) else datetime.now(UTC)

    if decision == "approve":
        new_decision: GateDecision = "approved"
        new_status = "approved"
    elif decision == "revise":
        new_decision = "revise"
        new_status = "draft"
    else:
        new_decision = "rejected"
        new_status = "retracted"

    return record.model_copy(
        update={
            "decision": new_decision,
            "article": record.article.model_copy(update={"status": new_status}),
            "reviewed_by": reviewer.strip(),
            "reviewed_at": ts,
            "review_note": note.strip() or None,
        }
    )


class EditorialGateAgent(BaseAgent[EditorialGateInput, EditorialGateOutput]):
    agent_id = "A15"
    agent_version = "0.1.0"
    quarantined = False

    async def run(
        self, inp: EditorialGateInput, ctx: AgentContext
    ) -> AgentOutput[EditorialGateOutput]:
        record = evaluate_release_gate(inp, packet_id=ctx.new_id(), now=ctx.clock.now())
        return AgentOutput(
            output=EditorialGateOutput(record=record),
            usage=Usage(),
            summary=f"Editorial gate decision: {record.decision} ({record.article.status}).",
            output_refs={"article_ids": [record.article.article_id]},
        )
