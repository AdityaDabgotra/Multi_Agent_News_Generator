"""Editorial pipeline (A12 Writer -> A14 Citation Integrity -> A13 Neutrality -> A15 Gate)."""

from __future__ import annotations

from uuid import UUID

from meridian.agents import AgentContext
from meridian.agents.a12_writer import (
    Genre,
    LedgerEntry,
    StoryWriterAgent,
    WriterInput,
    WriterOutput,
)
from meridian.agents.a13_neutrality import (
    NeutralityAuditInput,
    NeutralityAuditorAgent,
    NeutralityAuditOutput,
)
from meridian.agents.a14_citation_verifier import (
    CitationVerifierAgent,
    CitationVerifyInput,
    CitationVerifyOutput,
)
from meridian.agents.a15_editorial_gate import (
    EditorialGateAgent,
    EditorialGateInput,
    GateRecord,
)
from meridian.core import PROFILES, BudgetGovernor, Clock, SystemClock, uuid7
from meridian.models import ModelRouter
from meridian.orchestration.orchestrator import default_prompt_registry, node_idempotency_key
from meridian.orchestration.state import InvestigationCheckpoint
from meridian.prompting import PromptRegistry
from meridian.schemas import AgentTask, BudgetSlice, MeridianModel, Usage


class EditorialResult(MeridianModel):
    refused: bool = False
    refusal_reason: str | None = None
    gate: GateRecord | None = None
    writer: WriterOutput | None = None
    citation_audit: CitationVerifyOutput | None = None
    neutrality_audit: NeutralityAuditOutput | None = None
    revisions: int = 0
    usage: Usage = Usage()
    warnings: list[str] = []


def ledger_from_checkpoint(checkpoint: InvestigationCheckpoint) -> list[LedgerEntry]:
    """Build a verified claim ledger from a completed or partial InvestigationCheckpoint."""
    entries: list[LedgerEntry] = []
    for cid in checkpoint.selected_claim_ids:
        rec = checkpoint.claim_records.get(str(cid))
        if rec is None or rec.verification is None:
            continue
        evidence = rec.research.evidence if rec.research is not None else []
        entries.append(
            LedgerEntry(
                claim=rec.claim,
                verification=rec.verification,
                evidence=evidence,
            )
        )
    return entries


async def run_editorial_pipeline(
    ledger: list[LedgerEntry],
    router: ModelRouter,
    *,
    investigation_id: UUID | None = None,
    event_id: UUID | None = None,
    genre: Genre = "news",
    min_supported_claims: int = 1,
    publish_requires_human: bool = True,
    mentions_private_person: bool = False,
    max_revisions: int = 2,
    unknowns: list[str] | None = None,
    deterministic_only: bool = False,
    prompts: PromptRegistry | None = None,
    governor: BudgetGovernor | None = None,
    clock: Clock | None = None,
) -> EditorialResult:
    """Run A12 -> A14 -> A13 -> A15 with bounded automatic revision loop."""
    clk = clock or SystemClock()
    inv_id = investigation_id or uuid7()
    limits = PROFILES["standard"]
    gov = governor or BudgetGovernor(limits, name=f"ed-{inv_id}", clock=clk)
    reg = prompts or default_prompt_registry()
    ctx = AgentContext(router=router, prompts=reg, governor=gov, clock=clk)

    def task(agent_id: str, version: str, prompt: str, obj: str, rev: int) -> AgentTask:
        now = clk.now()
        return AgentTask(
            task_id=uuid7(),
            investigation_id=inv_id,
            agent_id=agent_id,
            agent_version=version,
            prompt_version=prompt,
            objective=obj,
            budget=BudgetSlice(
                max_llm_calls=limits.max_llm_calls,
                max_tokens=limits.max_tokens,
                max_tool_calls=0,
                deadline=now,
                max_depth=limits.max_depth,
            ),
            idempotency_key=node_idempotency_key(inv_id, agent_id, f"rev-{rev}", version, prompt),
            created_at=now,
        )

    usage = Usage()
    warnings: list[str] = []
    feedback: list[str] = []

    for revision in range(max_revisions + 1):
        w_out = await StoryWriterAgent().execute(
            task("A12", StoryWriterAgent.agent_version, "write_news@1", "draft article", revision),
            WriterInput(
                ledger=ledger,
                genre=genre,
                min_supported_claims=min_supported_claims,
                unknowns=list(unknowns or ()),
                event_id=event_id,
                version=revision + 1,
                revision_feedback=feedback,
                deterministic_only=deterministic_only,
            ),
            ctx,
        )
        usage = usage.plus(w_out.result.usage)
        warnings.extend(w_out.result.warnings)
        if w_out.output is None or w_out.output.refused or w_out.output.article is None:
            return EditorialResult(
                refused=True,
                refusal_reason=(
                    w_out.output.refusal_reason
                    if w_out.output is not None
                    else "writer execution failed"
                ),
                writer=w_out.output,
                revisions=revision,
                usage=usage,
                warnings=warnings,
            )

        article = w_out.output.article
        cit_out = await CitationVerifierAgent().execute(
            task(
                "A14",
                CitationVerifierAgent.agent_version,
                "citation_borderline@1",
                "verify citations",
                revision,
            ),
            CitationVerifyInput(
                article=article,
                ledger=ledger,
                writer_family=w_out.output.writer_family,
                deterministic_only=deterministic_only,
            ),
            ctx,
        )
        usage = usage.plus(cit_out.result.usage)
        warnings.extend(cit_out.result.warnings)
        citation_audit = cit_out.output or CitationVerifyOutput(
            passed=False, blocking_failures=["citation verifier failed"]
        )

        neu_out = await NeutralityAuditorAgent().execute(
            task(
                "A13",
                NeutralityAuditorAgent.agent_version,
                "neutrality_audit@1",
                "audit neutrality",
                revision,
            ),
            NeutralityAuditInput(
                article=article,
                ledger=ledger,
                writer_family=w_out.output.writer_family,
                deterministic_only=deterministic_only,
            ),
            ctx,
        )
        usage = usage.plus(neu_out.result.usage)
        warnings.extend(neu_out.result.warnings)
        neutrality_audit = neu_out.output

        gate_out = await EditorialGateAgent().execute(
            task("A15", EditorialGateAgent.agent_version, "gate", "apply release gate", revision),
            EditorialGateInput(
                article=article,
                ledger=ledger,
                citation_audit=citation_audit,
                neutrality_audit=neutrality_audit,
                publish_requires_human=publish_requires_human,
                mentions_private_person=mentions_private_person,
                revision_count=revision,
                max_revisions=max_revisions,
            ),
            ctx,
        )
        usage = usage.plus(gate_out.result.usage)
        warnings.extend(gate_out.result.warnings)
        if gate_out.output is None:
            return EditorialResult(
                refused=True,
                refusal_reason="editorial gate execution failed",
                writer=w_out.output,
                citation_audit=citation_audit,
                neutrality_audit=neutrality_audit,
                revisions=revision,
                usage=usage,
                warnings=warnings,
            )
        gate_record = gate_out.output.record
        if gate_record.decision != "revise" or revision >= max_revisions:
            return EditorialResult(
                refused=False,
                gate=gate_record,
                writer=w_out.output,
                citation_audit=citation_audit,
                neutrality_audit=neutrality_audit,
                revisions=revision,
                usage=usage,
                warnings=warnings,
            )
        feedback = list(gate_record.revision_instructions)

    raise AssertionError("unreachable")
