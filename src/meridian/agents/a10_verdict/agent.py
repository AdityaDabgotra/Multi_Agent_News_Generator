"""A10 Verdict Synthesizer: deterministic decision table + validated LLM justification."""

from __future__ import annotations

from typing import Literal

from meridian.agents.a10_verdict.schemas import (
    RawVerdictJustification,
    VerdictInput,
    VerdictOutput,
)
from meridian.agents.a10_verdict.validator import validate_justification
from meridian.agents.base import AgentContext, AgentOutput, BaseAgent
from meridian.models import Message, RouterError
from meridian.prompting import data_text
from meridian.schemas import Usage
from meridian.synthesis import ResearchFacts, build_verification
from meridian.verification import aggregate_compound

JUSTIFY_PROMPT = "verdict_justify"


class VerdictSynthesizerAgent(BaseAgent[VerdictInput, VerdictOutput]):
    agent_id = "A10"
    agent_version = "0.1.0"
    quarantined = False

    async def run(self, inp: VerdictInput, ctx: AgentContext) -> AgentOutput[VerdictOutput]:
        facts = ResearchFacts(
            origins_read=inp.origins_read,
            complete=inp.complete,
            circular_origin_ids=frozenset(inp.circular_origin_ids),
        )
        base_result = build_verification(
            inp.claim,
            inp.evidence,
            facts,
            now=ctx.clock.now(),
            policy=inp.policy,
            reliability=inp.reliability,
            adversarial=inp.adversarial,
            temporal_flags=frozenset(inp.temporal_flags),
            scope_mismatch=inp.scope_mismatch,
            excluded_evidence_ids=inp.excluded_evidence_ids,
            plan_coverage=inp.plan_coverage,
            verification_id=ctx.new_id(),
        )
        if inp.adversarial_queries:
            base_result = base_result.model_copy(
                update={"adversarial_queries": [q[:500] for q in inp.adversarial_queries[:20]]}
            )
        aggregated = (
            aggregate_compound([r.label for r in inp.atom_results]) if inp.atom_results else None
        )
        excluded = set(inp.excluded_evidence_ids)
        counted = [e for e in inp.evidence if e.evidence_id not in excluded]
        if inp.deterministic_only or not counted or not ctx.router.has_role(JUSTIFY_PROMPT):
            return AgentOutput(
                output=VerdictOutput(
                    result=base_result,
                    justification_source="deterministic",
                    aggregated_label=aggregated,
                ),
                usage=Usage(),
                summary=(
                    f"Verdict {base_result.label.value} ({base_result.rule_id}, deterministic)."
                ),
                output_refs={"claim_ids": [inp.claim.claim_id]},
            )

        ev_rows = [
            {
                "id": str(e.evidence_id),
                "publisher": data_text(e.publisher, limit=80),
                "date": e.published_at.date().isoformat() if e.published_at else "undated",
                "stance": e.stance.value,
                "group": str(e.origin_group_id)[:8] if e.origin_group_id else "none",
                "directness": e.directness.value,
                "quote": data_text(e.excerpt, limit=250),
            }
            for e in counted[:12]
        ]
        rendered = ctx.prompts.render(
            JUSTIFY_PROMPT,
            label=base_result.label.value,
            rule_id=base_result.rule_id,
            n_support=base_result.strength.n_support_groups,
            n_refute=base_result.strength.n_refute_groups,
            coverage=f"{base_result.strength.coverage:.2f}",
            flags=", ".join(sorted(f.value for f in inp.temporal_flags)) or "none",
            example_id=str(counted[0].evidence_id),
            claim_id=str(inp.claim.claim_id),
            claim_text=data_text(inp.claim.text, limit=600),
            evidence=ev_rows,
        )
        warnings: list[str] = []
        usage = Usage()
        source: Literal["llm", "deterministic"] = "deterministic"
        final_result = base_result
        try:
            reply = await ctx.router.complete(
                rendered.model_role,
                [Message("system", rendered.system), Message("user", rendered.user)],
                RawVerdictJustification,
                ctx.governor,
                max_tokens=800,
            )
            usage = reply.usage
            if reply.repairs:
                warnings.append(f"model output needed {reply.repairs} repair attempt(s)")
            ok, problem = validate_justification(
                reply.value.justification,
                label=base_result.label,
                allowed_evidence_ids=[e.evidence_id for e in counted],
            )
            if ok:
                cleaned_missing = [
                    " ".join(m.split())[:500] for m in reply.value.missing_information if m.strip()
                ][:5]
                final_result = base_result.model_copy(
                    update={
                        "justification": " ".join(reply.value.justification.split())[:2000],
                        "missing_information": cleaned_missing or base_result.missing_information,
                    }
                )
                source = "llm"
            else:
                warnings.append(f"LLM justification rejected ({problem}); kept deterministic text")
        except RouterError as exc:
            warnings.append(
                f"verdict_justify model failed ({exc.code.value}); kept deterministic text"
            )

        return AgentOutput(
            output=VerdictOutput(
                result=final_result,
                justification_source=source,
                aggregated_label=aggregated,
            ),
            usage=usage,
            summary=f"Verdict {final_result.label.value} ({final_result.rule_id}, {source}).",
            warnings=warnings,
            output_refs={
                "claim_ids": [inp.claim.claim_id],
                "verification_ids": [final_result.verification_id],
            },
        )
