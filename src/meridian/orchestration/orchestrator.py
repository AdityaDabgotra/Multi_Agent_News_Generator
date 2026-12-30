"""A01 Case Orchestrator: deterministic investigation pipeline with budgets & checkpoints."""

from __future__ import annotations

import asyncio
import re
from collections.abc import Callable, Mapping
from datetime import date, datetime
from typing import Literal
from uuid import UUID

from pydantic import Field

from meridian.agents import AgentContext
from meridian.agents.a02_planner import (
    PROMPTS_DIR as PLANNER_PROMPTS,
)
from meridian.agents.a02_planner import (
    ClaimPlan,
    ClaimPlanInput,
    ClaimPlannerAgent,
    InvestigationPlanInput,
    InvestigationPlannerAgent,
    ProfileName,
    template_claim_plan,
)
from meridian.agents.a03_claim_extractor import PROMPTS_DIR as EXTRACT_PROMPTS
from meridian.agents.a03_claim_extractor import ClaimExtractionInput, ClaimExtractorAgent
from meridian.agents.a04_reader import PROMPTS_DIR as READER_PROMPTS
from meridian.agents.a04_research import (
    FetchFailed,
    FetchPort,
    ResearchAgent,
    ResearchInput,
    ResearchOutput,
    SearchPort,
)
from meridian.agents.a04_research.selection import DEFAULT_SKIP_DOMAINS, domain_of
from meridian.agents.a05_evidence_analyst import PROMPTS_DIR as ANALYST_PROMPTS
from meridian.agents.a06_provenance import (
    PROMPTS_DIR as PROVENANCE_PROMPTS,
)
from meridian.agents.a06_provenance import (
    ProvenanceAnalystAgent,
    ProvenanceDocInput,
    ProvenanceInput,
    ProvenanceOutput,
)
from meridian.agents.a08_numeric import (
    PROMPTS_DIR as NUMERIC_PROMPTS,
)
from meridian.agents.a08_numeric import (
    NumericCheckInput,
    NumericCheckResult,
    NumericVerifierAgent,
)
from meridian.agents.a10_verdict import (
    PROMPTS_DIR as VERDICT_PROMPTS,
)
from meridian.agents.a10_verdict import (
    VerdictInput,
    VerdictSynthesizerAgent,
)
from meridian.agents.a12_writer import PROMPTS_DIR as WRITER_PROMPTS
from meridian.agents.a13_neutrality import PROMPTS_DIR as NEUTRALITY_PROMPTS
from meridian.agents.a14_citation_verifier import PROMPTS_DIR as CITATION_PROMPTS
from meridian.agents.a17_summarizer import PROMPTS_DIR as SUMMARIZER_PROMPTS
from meridian.agents.a18_pitcher import PROMPTS_DIR as PITCH_PROMPTS
from meridian.agents.a19_claim_grouper import PROMPTS_DIR as GROUPER_PROMPTS
from meridian.core import (
    PROFILES,
    BudgetError,
    BudgetGovernor,
    BudgetLimits,
    Clock,
    KillSwitch,
    SystemClock,
    uuid7,
)
from meridian.core.textutil import sha256_hex
from meridian.evidence.numbers import extract_numbers, strip_dates
from meridian.evidence.temporal import temporal_flags, time_reference
from meridian.models import ModelRouter
from meridian.orchestration.state import (
    TERMINAL_STAGES,
    CheckpointStore,
    ClaimRunRecord,
    InMemoryCheckpointStore,
    InvestigationCheckpoint,
    InvestigationStage,
    transition_checkpoint,
)
from meridian.prompting import PromptRegistry
from meridian.schemas import (
    AdversarialOutcome,
    AgentTask,
    BudgetSlice,
    Claim,
    ClaimType,
    FailureCode,
    Label,
    MeridianModel,
    SourceType,
    Stance,
    Usage,
)
from meridian.synthesis import coverage_from_plan, select_claims
from meridian.verification import VerificationPolicy, default_policy

_NUMERIC_CUE_RE = re.compile(
    r"\b(percent|percentage|ratio|rate|per capita|times|fold|rank|ranked|million|billion)\b",
    re.IGNORECASE,
)
_COMPLETE_STOPS = frozenset({"enough_origins", "max_pages", "queries_exhausted"})
_CHALLENGED_LABELS = frozenset(
    {Label.SUPPORTED, Label.STRONGLY_SUPPORTED, Label.PARTIALLY_SUPPORTED}
)


def default_prompt_registry() -> PromptRegistry:
    """Build a PromptRegistry containing all investigation and editorial agent templates."""
    return PromptRegistry(
        PLANNER_PROMPTS,
        EXTRACT_PROMPTS,
        READER_PROMPTS,
        ANALYST_PROMPTS,
        PROVENANCE_PROMPTS,
        NUMERIC_PROMPTS,
        VERDICT_PROMPTS,
        WRITER_PROMPTS,
        NEUTRALITY_PROMPTS,
        CITATION_PROMPTS,
        SUMMARIZER_PROMPTS,
        GROUPER_PROMPTS,
        PITCH_PROMPTS,
    )


def node_idempotency_key(
    investigation_id: UUID,
    node: str,
    input_ref: str,
    agent_version: str,
    prompt_version: str,
) -> str:
    """Deterministic idempotency key per blueprint section 4.4."""
    raw = f"{investigation_id}:{node}:{input_ref}:{agent_version}:{prompt_version}"
    return f"sha256:{sha256_hex(raw)}"


def should_run_numeric(claim: Claim) -> bool:
    """Blueprint 4.5: A08 runs on quantities, percentages, rankings, or comparisons."""
    if claim.claim_type is ClaimType.STATISTIC:
        return True
    if extract_numbers(strip_dates(claim.text)):
        return True
    return bool(_NUMERIC_CUE_RE.search(claim.text))


def should_run_provenance(doc_count: int) -> bool:
    """Blueprint 4.5: A06 runs when >= 2 candidate evidence documents exist."""
    return doc_count >= 2


def _adversarial_outcome(output: ResearchOutput) -> AdversarialOutcome:
    copies = {o.group_id for o in output.origins if o.copy_of_input}
    new_ids = set(output.challenge_evidence_ids)
    if any(
        e.evidence_id in new_ids and e.stance is Stance.REFUTES and e.origin_group_id not in copies
        for e in output.evidence
    ):
        return AdversarialOutcome.FOUND_REFUTATION
    if output.challenge_pages_read >= 2 and output.challenge_stop in _COMPLETE_STOPS:
        return AdversarialOutcome.NONE_FOUND
    return AdversarialOutcome.NOT_RUN


def _plan_coverage(plan: ClaimPlan | None, output: ResearchOutput) -> float | None:
    if plan is None:
        return None
    must_total = sum(1 for q in plan.questions if q.must_answer)
    opt_total = len(plan.questions) - must_total
    answered = set(output.answered_question_ids)
    must_ans = sum(1 for q in plan.questions if q.must_answer and q.question_id in answered)
    opt_ans = sum(1 for q in plan.questions if not q.must_answer and q.question_id in answered)
    expected_types = {t for q in plan.questions for t in q.evidence_types}
    return coverage_from_plan(
        must_answer_total=must_total,
        must_answer_answered=must_ans,
        optional_total=opt_total,
        optional_answered=opt_ans,
        expected_source_types=expected_types,
        seen_source_types=set(output.seen_source_types),
        complete=output.stop_reason in _COMPLETE_STOPS,
    )


class InvestigationRequest(MeridianModel):
    article_text: str | None = None
    article_url: str | None = None
    article_date: datetime | None = None
    claims: list[Claim] = Field(default_factory=list)
    profile: ProfileName = "standard"
    max_claims: int = Field(default=3, ge=1, le=10)
    extract_max: int = Field(default=6, ge=1, le=30)
    min_check_worthiness: float = Field(default=0.0, ge=0.0, le=1.0)
    plan_mode: Literal["off", "template", "auto"] = "auto"
    challenge_mode: Literal["auto", "always", "off"] = "auto"
    max_rounds: int = Field(default=3, ge=1, le=5)
    max_pages: int = Field(default=4, ge=1, le=30)
    min_origins: int = Field(default=3, ge=1, le=10)
    date_to: date | None = None
    exclude_fact_check: bool = False
    check_context: bool = True
    stance_prompt_version: int | None = Field(default=None, ge=1)
    deterministic_specialists: bool = False


class CaseOrchestrator:
    """A01 Deterministic Investigation Supervisor with checkpointing and budget governor."""

    def __init__(
        self,
        router: ModelRouter,
        *,
        search: SearchPort | None = None,
        fetch: FetchPort | None = None,
        prompts: PromptRegistry | None = None,
        checkpoint_store: CheckpointStore | None = None,
        verification_policy: VerificationPolicy | None = None,
        profiles: Mapping[str, BudgetLimits] | None = None,
        clock: Clock | None = None,
        kill_switch: KillSwitch | None = None,
    ) -> None:
        self._router = router
        self._search = search
        self._fetch = fetch
        self._prompts = prompts or default_prompt_registry()
        self._store = checkpoint_store or InMemoryCheckpointStore()
        self._policy = verification_policy or default_policy()
        self._profiles = dict(profiles) if profiles is not None else dict(PROFILES)
        self._clock = clock or SystemClock()
        self._kill_switch = kill_switch

    def _save(self, cp: InvestigationCheckpoint) -> InvestigationCheckpoint:
        self._store.save(cp)
        return cp

    def _task(
        self,
        cp: InvestigationCheckpoint,
        agent_id: str,
        version: str,
        prompt_version: str,
        objective: str,
        input_ref: str,
        limits: BudgetLimits,
    ) -> AgentTask:
        now = self._clock.now()
        return AgentTask(
            task_id=uuid7(),
            investigation_id=cp.investigation_id,
            agent_id=agent_id,
            agent_version=version,
            prompt_version=prompt_version,
            objective=objective,
            budget=BudgetSlice(
                max_llm_calls=limits.max_llm_calls,
                max_tokens=limits.max_tokens,
                max_tool_calls=limits.max_tool_calls,
                deadline=now,
                max_depth=limits.max_depth,
            ),
            idempotency_key=node_idempotency_key(
                cp.investigation_id, agent_id, input_ref, version, prompt_version
            ),
            created_at=now,
        )

    def _ctx(self, governor: BudgetGovernor) -> AgentContext:
        return AgentContext(
            router=self._router,
            prompts=self._prompts,
            governor=governor,
            clock=self._clock,
        )

    async def run(
        self,
        request: InvestigationRequest,
        *,
        investigation_id: UUID | None = None,
    ) -> InvestigationCheckpoint:
        now = self._clock.now()
        inv_id = investigation_id or uuid7()
        cp = InvestigationCheckpoint(
            investigation_id=inv_id,
            profile=request.profile,
            article_id=uuid7(),
            article_text=request.article_text,
            article_url=request.article_url,
            article_date=request.article_date or now,
            claims=list(request.claims),
            created_at=now,
            updated_at=now,
        )
        cp = self._save(cp)
        return await self._execute(cp, request)

    async def resume(
        self, investigation_id: UUID, request: InvestigationRequest
    ) -> InvestigationCheckpoint:
        cp = self._store.load(investigation_id)
        if cp is None:
            raise ValueError(f"no checkpoint found for investigation {investigation_id}")
        if cp.stage in TERMINAL_STAGES:
            return cp
        return await self._execute(cp, request)

    async def _execute(
        self, cp: InvestigationCheckpoint, request: InvestigationRequest
    ) -> InvestigationCheckpoint:
        limits = self._profiles.get(request.profile, PROFILES["standard"])
        root_gov = BudgetGovernor(
            limits,
            name=f"inv-{cp.investigation_id}",
            clock=self._clock,
            kill_switch=self._kill_switch,
        )
        try:
            if cp.stage is InvestigationStage.CREATED:
                cp = self._save(
                    transition_checkpoint(cp, InvestigationStage.INTAKE, at=self._clock.now())
                )
            if cp.stage is InvestigationStage.INTAKE:
                cp = await self._step_intake(cp, request)
                if cp.stage in TERMINAL_STAGES:
                    return cp
            if cp.stage is InvestigationStage.EXTRACT_CLAIMS:
                cp = await self._step_extract(cp, request, root_gov, limits)
                if cp.stage in TERMINAL_STAGES:
                    return cp
            if cp.stage is InvestigationStage.TRIAGE:
                cp = self._step_triage(cp, request)
                if cp.stage in TERMINAL_STAGES:
                    return cp
            if cp.stage is InvestigationStage.PLAN_INVESTIGATION:
                cp = await self._step_plan_investigation(cp, request, root_gov, limits)
            if cp.stage is InvestigationStage.INVESTIGATING_CLAIMS:
                cp = await self._step_investigate_claims(cp, request, root_gov, limits)
            return cp
        except BudgetError as exc:
            cp = cp.model_copy(
                update={"warnings": [*cp.warnings, f"investigation stopped by budget: {exc}"]}
            )
            if cp.stage not in TERMINAL_STAGES:
                cp = transition_checkpoint(
                    cp, InvestigationStage.PARTIAL, at=self._clock.now(), note=str(exc)
                )
            return self._save(cp)

    async def _step_intake(
        self, cp: InvestigationCheckpoint, request: InvestigationRequest
    ) -> InvestigationCheckpoint:
        if cp.claims:
            return self._save(
                transition_checkpoint(
                    cp, InvestigationStage.TRIAGE, at=self._clock.now(), note="claims pre-supplied"
                )
            )
        if cp.article_text and cp.article_text.strip():
            return self._save(
                transition_checkpoint(cp, InvestigationStage.EXTRACT_CLAIMS, at=self._clock.now())
            )
        if request.article_url:
            if self._fetch is None:
                cp = cp.model_copy(
                    update={"warnings": [*cp.warnings, "no FetchPort configured for article_url"]}
                )
                return self._save(
                    transition_checkpoint(
                        cp,
                        InvestigationStage.FAILED,
                        at=self._clock.now(),
                        note="missing FetchPort",
                    )
                )
            try:
                doc = await self._fetch.fetch(request.article_url)
            except FetchFailed as exc:
                cp = cp.model_copy(
                    update={"warnings": [*cp.warnings, f"article fetch failed: {exc.detail}"]}
                )
                return self._save(
                    transition_checkpoint(
                        cp, InvestigationStage.FAILED, at=self._clock.now(), note=exc.code
                    )
                )
            cp = cp.model_copy(
                update={
                    "article_text": doc.text,
                    "article_url": doc.snapshot.final_url,
                    "article_date": request.article_date
                    or doc.snapshot.published_at
                    or cp.article_date,
                }
            )
            return self._save(
                transition_checkpoint(cp, InvestigationStage.EXTRACT_CLAIMS, at=self._clock.now())
            )
        cp = cp.model_copy(update={"warnings": [*cp.warnings, "no article or claims supplied"]})
        return self._save(
            transition_checkpoint(
                cp, InvestigationStage.FAILED, at=self._clock.now(), note="empty input"
            )
        )

    async def _step_extract(
        self,
        cp: InvestigationCheckpoint,
        request: InvestigationRequest,
        root_gov: BudgetGovernor,
        limits: BudgetLimits,
    ) -> InvestigationCheckpoint:
        extract_key = node_idempotency_key(
            cp.investigation_id,
            "A03",
            str(cp.article_id),
            ClaimExtractorAgent.agent_version,
            "default",
        )
        if extract_key not in cp.completed_node_keys:
            if cp.article_text is None:
                raise ValueError("Cannot extract claims without article text in the checkpoint")
            outcome = await ClaimExtractorAgent().execute(
                self._task(
                    cp,
                    "A03",
                    ClaimExtractorAgent.agent_version,
                    "default",
                    "extract claims",
                    str(cp.article_id),
                    limits,
                ),
                ClaimExtractionInput(
                    article_id=cp.article_id,
                    article_text=cp.article_text,
                    article_date=cp.article_date,
                    source_url=cp.article_url,
                    max_claims=request.extract_max,
                ),
                self._ctx(root_gov),
            )
            cp = cp.model_copy(update={"usage": cp.usage.plus(outcome.result.usage)})
            if outcome.output is None:
                err = outcome.result.error
                msg = f"claim extraction failed: {err.code.value if err else 'unknown'}"
                cp = cp.model_copy(update={"warnings": [*cp.warnings, msg]})
                stop_stage = (
                    InvestigationStage.PARTIAL
                    if err is not None
                    and err.code
                    in (
                        FailureCode.BUDGET_EXHAUSTED,
                        FailureCode.POLICY_BLOCKED,
                        FailureCode.TIMEOUT,
                    )
                    else InvestigationStage.FAILED
                )
                return self._save(
                    transition_checkpoint(cp, stop_stage, at=self._clock.now(), note=msg)
                )
            cp = cp.model_copy(
                update={
                    "claims": outcome.output.claims,
                    "completed_node_keys": [*cp.completed_node_keys, extract_key],
                    "warnings": [*cp.warnings, *outcome.result.warnings],
                }
            )
        return self._save(
            transition_checkpoint(cp, InvestigationStage.TRIAGE, at=self._clock.now())
        )

    def _step_triage(
        self, cp: InvestigationCheckpoint, request: InvestigationRequest
    ) -> InvestigationCheckpoint:
        picked = select_claims(
            cp.claims,
            request.max_claims,
            min_check_worthiness=request.min_check_worthiness,
        )
        records = {
            str(c.claim_id): cp.claim_records.get(str(c.claim_id), ClaimRunRecord(claim=c))
            for c in picked.selected
        }
        cp = cp.model_copy(
            update={
                "selected_claim_ids": [c.claim_id for c in picked.selected],
                "skipped_claims": [f"{s.reason}: {s.claim.text[:120]}" for s in picked.skipped],
                "claim_records": records,
            }
        )
        if not picked.selected:
            return self._save(
                transition_checkpoint(
                    cp,
                    InvestigationStage.COMPLETED,
                    at=self._clock.now(),
                    note="no verifiable claims selected",
                )
            )
        next_stage = (
            InvestigationStage.PLAN_INVESTIGATION
            if request.plan_mode != "off"
            else InvestigationStage.INVESTIGATING_CLAIMS
        )
        return self._save(transition_checkpoint(cp, next_stage, at=self._clock.now()))

    async def _step_plan_investigation(
        self,
        cp: InvestigationCheckpoint,
        request: InvestigationRequest,
        root_gov: BudgetGovernor,
        limits: BudgetLimits,
    ) -> InvestigationCheckpoint:
        plan_key = node_idempotency_key(
            cp.investigation_id,
            "A02_inv",
            str(cp.article_id),
            InvestigationPlannerAgent.agent_version,
            "plan_investigation@1",
        )
        if plan_key not in cp.completed_node_keys:
            selected_claims = [cp.claim_records[str(cid)].claim for cid in cp.selected_claim_ids]
            template_only = request.plan_mode == "template" or not self._router.has_role(
                "plan_investigation"
            )
            outcome = await InvestigationPlannerAgent().execute(
                self._task(
                    cp,
                    "A02",
                    InvestigationPlannerAgent.agent_version,
                    "plan_investigation@1",
                    "prioritize investigation claims",
                    str(cp.article_id),
                    limits,
                ),
                InvestigationPlanInput(
                    claims=selected_claims,
                    profile=request.profile,
                    use_template_only=template_only,
                ),
                self._ctx(root_gov),
            )
            cp = cp.model_copy(update={"usage": cp.usage.plus(outcome.result.usage)})
            if outcome.output is not None:
                valid = set(cp.selected_claim_ids)
                ordered = [
                    p.claim_id
                    for p in outcome.output.plan.prioritized_claims
                    if p.claim_id in valid
                ]
                for cid in cp.selected_claim_ids:
                    if cid not in ordered:
                        ordered.append(cid)
                cp = cp.model_copy(
                    update={
                        "investigation_plan": outcome.output.plan,
                        "selected_claim_ids": ordered,
                        "completed_node_keys": [*cp.completed_node_keys, plan_key],
                    }
                )
        return self._save(
            transition_checkpoint(cp, InvestigationStage.INVESTIGATING_CLAIMS, at=self._clock.now())
        )

    async def _step_investigate_claims(
        self,
        cp: InvestigationCheckpoint,
        request: InvestigationRequest,
        root_gov: BudgetGovernor,
        limits: BudgetLimits,
    ) -> InvestigationCheckpoint:
        pending_ids = [
            cid for cid in cp.selected_claim_ids if cp.claim_records[str(cid)].status != "completed"
        ]
        if not pending_ids:
            return self._save(
                transition_checkpoint(
                    cp, InvestigationStage.COMPLETED, at=self._clock.now(), note="all resumed"
                )
            )
        sem = asyncio.Semaphore(max(1, limits.max_parallel))
        per_claim_limits = limits.split(max(1, len(pending_ids)))
        lock = asyncio.Lock()

        async def run_one(idx: int, claim_id: UUID) -> None:
            async with sem:
                claim_gov = root_gov.child(f"claim-{idx}", per_claim_limits)
                record = cp.claim_records[str(claim_id)]
                updated_record, claim_usage, node_keys, warns = await self._run_claim_subgraph(
                    cp, record, request, claim_gov, per_claim_limits
                )
                async with lock:
                    cp.claim_records[str(claim_id)] = updated_record
                    for k in node_keys:
                        if k not in cp.completed_node_keys:
                            cp.completed_node_keys.append(k)
                    cp_usage = cp.usage.plus(claim_usage)
                    cp.usage = cp_usage
                    cp.warnings.extend(warns)
                    self._store.save(cp)

        await asyncio.gather(*(run_one(i, cid) for i, cid in enumerate(pending_ids, start=1)))

        statuses = [cp.claim_records[str(cid)].status for cid in cp.selected_claim_ids]
        if all(s == "completed" for s in statuses):
            final_stage = InvestigationStage.COMPLETED
        elif any(s in ("completed", "partial") for s in statuses):
            final_stage = InvestigationStage.PARTIAL
        else:
            final_stage = InvestigationStage.FAILED
        return self._save(transition_checkpoint(cp, final_stage, at=self._clock.now()))

    async def _run_claim_subgraph(
        self,
        cp: InvestigationCheckpoint,
        record: ClaimRunRecord,
        request: InvestigationRequest,
        governor: BudgetGovernor,
        limits: BudgetLimits,
    ) -> tuple[ClaimRunRecord, Usage, list[str], list[str]]:
        claim = record.claim
        usage = Usage()
        completed_keys: list[str] = []
        warnings: list[str] = []
        ctx = self._ctx(governor)
        as_of = cp.article_date.date()

        # 1. A02 Claim Plan
        plan = record.plan
        plan_key = node_idempotency_key(
            cp.investigation_id,
            "A02_claim",
            str(claim.claim_id),
            ClaimPlannerAgent.agent_version,
            "plan_claim@1",
        )
        if plan is None and request.plan_mode != "off" and plan_key not in cp.completed_node_keys:
            template_only = request.plan_mode == "template" or not self._router.has_role(
                "plan_claim"
            )
            plan_out = await ClaimPlannerAgent().execute(
                self._task(
                    cp,
                    "A02",
                    ClaimPlannerAgent.agent_version,
                    "plan_claim@1",
                    "plan claim verification",
                    str(claim.claim_id),
                    limits,
                ),
                ClaimPlanInput(
                    claim=claim,
                    max_tool_calls=max(1, limits.max_tool_calls),
                    use_template_only=template_only,
                ),
                ctx,
            )
            usage = usage.plus(plan_out.result.usage)
            warnings.extend(plan_out.result.warnings)
            plan = (
                plan_out.output.plan
                if plan_out.output is not None
                else template_claim_plan(claim, max_tool_calls=max(1, limits.max_tool_calls))
            )
            completed_keys.append(plan_key)
            record = record.model_copy(update={"plan": plan})

        # 2. A04+A05 Research
        research = record.research
        res_key = node_idempotency_key(
            cp.investigation_id, "A04", str(claim.claim_id), ResearchAgent.agent_version, "research"
        )
        if research is None and res_key not in cp.completed_node_keys:
            if self._search is None or self._fetch is None:
                return (
                    record.model_copy(
                        update={"status": "failed", "error": "missing SearchPort or FetchPort"}
                    ),
                    usage,
                    completed_keys,
                    [*warnings, "missing SearchPort or FetchPort for claim research"],
                )
            skip = list(DEFAULT_SKIP_DOMAINS)
            if cp.article_url:
                own = domain_of(cp.article_url)
                if own:
                    skip.append(own)
            challenge_fn = self._challenge_fn(request, claim, plan, as_of)
            res_out = await ResearchAgent(self._search, self._fetch, challenge_fn).execute(
                self._task(
                    cp,
                    "A04",
                    ResearchAgent.agent_version,
                    "research",
                    "research claim",
                    str(claim.claim_id),
                    limits,
                ),
                ResearchInput(
                    claim=claim,
                    max_rounds=request.max_rounds,
                    max_pages=request.max_pages,
                    min_decisive_origins=request.min_origins,
                    date_to=request.date_to,
                    skip_domains=skip,
                    exclude_fact_check=request.exclude_fact_check,
                    check_context=request.check_context,
                    stance_prompt_version=request.stance_prompt_version,
                    input_text=cp.article_text,
                    plan=plan,
                ),
                ctx,
            )
            usage = usage.plus(res_out.result.usage)
            warnings.extend(res_out.result.warnings)
            if res_out.output is None:
                err = res_out.result.error
                msg = f"{err.code.value}: {err.message}" if err else "research failed"
                return (
                    record.model_copy(update={"status": "failed", "error": msg}),
                    usage,
                    completed_keys,
                    warnings,
                )
            research = res_out.output
            completed_keys.append(res_key)
            record = record.model_copy(update={"research": research})

        if research is None:
            raise ValueError("Cannot verify a claim without its research record")

        # 3. A06 Provenance Analyst (conditional on >= 2 analyzed docs)
        provenance: ProvenanceOutput | None = record.provenance
        analyzed_docs = [
            d for d in research.documents if d.snapshot_id is not None and d.evidence_ids
        ]
        prov_key = node_idempotency_key(
            cp.investigation_id,
            "A06",
            str(claim.claim_id),
            ProvenanceAnalystAgent.agent_version,
            "attribution_extract@1",
        )
        if (
            provenance is None
            and should_run_provenance(len(analyzed_docs))
            and prov_key not in cp.completed_node_keys
        ):
            ev_by_id = {e.evidence_id: e for e in research.evidence}
            doc_inputs = [
                ProvenanceDocInput(
                    doc_id=d.snapshot_id,
                    text="\n\n".join(
                        ev_by_id[eid].excerpt for eid in d.evidence_ids if eid in ev_by_id
                    ),
                    domain=d.domain,
                    published_at=d.published_at,
                    is_primary_record=(
                        any(
                            ev_by_id[eid].evidence_type is SourceType.PRIMARY_OFFICIAL
                            for eid in d.evidence_ids
                            if eid in ev_by_id
                        )
                    ),
                    quotes=[ev_by_id[eid].excerpt for eid in d.evidence_ids if eid in ev_by_id],
                )
                for d in analyzed_docs
                if d.snapshot_id is not None
            ]
            prov_out = await ProvenanceAnalystAgent().execute(
                self._task(
                    cp,
                    "A06",
                    ProvenanceAnalystAgent.agent_version,
                    "attribution_extract@1",
                    "analyze source provenance",
                    str(claim.claim_id),
                    limits,
                ),
                ProvenanceInput(
                    documents=doc_inputs,
                    deterministic_only=request.deterministic_specialists,
                ),
                ctx,
            )
            usage = usage.plus(prov_out.result.usage)
            warnings.extend(prov_out.result.warnings)
            if prov_out.output is not None:
                provenance = prov_out.output
                completed_keys.append(prov_key)
                record = record.model_copy(update={"provenance": provenance})

        # 4. A08 Numeric Verifier (conditional on numeric claim)
        numeric: NumericCheckResult | None = record.numeric
        num_key = node_idempotency_key(
            cp.investigation_id,
            "A08",
            str(claim.claim_id),
            NumericVerifierAgent.agent_version,
            "numeric_spec@1",
        )
        if numeric is None and should_run_numeric(claim) and num_key not in cp.completed_node_keys:
            num_out = await NumericVerifierAgent().execute(
                self._task(
                    cp,
                    "A08",
                    NumericVerifierAgent.agent_version,
                    "numeric_spec@1",
                    "verify numeric claim",
                    str(claim.claim_id),
                    limits,
                ),
                NumericCheckInput(
                    claim=claim,
                    evidence=research.evidence,
                    deterministic_only=request.deterministic_specialists,
                ),
                ctx,
            )
            usage = usage.plus(num_out.result.usage)
            warnings.extend(num_out.result.warnings)
            if num_out.output is not None:
                numeric = num_out.output.result
                completed_keys.append(num_key)
                record = record.model_copy(update={"numeric": numeric})

        # 5. A07 Temporal check
        copies = {o.group_id for o in research.origins if o.copy_of_input}
        support_dates = [
            e.published_at.date() if e.published_at else None
            for e in research.evidence
            if e.stance is Stance.SUPPORTS and e.origin_group_id not in copies
        ]
        tflags = sorted(
            temporal_flags(time_reference(claim.text, as_of), support_dates),
            key=lambda f: f.value,
        )

        # 6. A10 Verdict Synthesizer
        independent = [o for o in research.origins if not o.copy_of_input]
        scope_mismatch = bool(
            numeric and numeric.outcome in ("unit_issue", "denominator_issue", "mismatch")
        )
        verdict_key = node_idempotency_key(
            cp.investigation_id,
            "A10",
            str(claim.claim_id),
            VerdictSynthesizerAgent.agent_version,
            "verdict_justify@1",
        )
        verdict_out = await VerdictSynthesizerAgent().execute(
            self._task(
                cp,
                "A10",
                VerdictSynthesizerAgent.agent_version,
                "verdict_justify@1",
                "synthesize verdict",
                str(claim.claim_id),
                limits,
            ),
            VerdictInput(
                claim=claim,
                evidence=research.evidence,
                origins_read=len(independent),
                complete=research.stop_reason in _COMPLETE_STOPS,
                circular_origin_ids=[o.group_id for o in independent if o.circular],
                plan_coverage=_plan_coverage(plan, research),
                adversarial=_adversarial_outcome(research),
                adversarial_queries=[q.query for q in research.queries if q.challenge],
                temporal_flags=tflags,
                scope_mismatch=scope_mismatch,
                excluded_evidence_ids=[
                    e.evidence_id for e in research.evidence if e.origin_group_id in copies
                ],
                policy=self._policy,
                deterministic_only=request.deterministic_specialists,
            ),
            ctx,
        )
        usage = usage.plus(verdict_out.result.usage)
        warnings.extend(verdict_out.result.warnings)
        if verdict_out.output is None:
            return (
                record.model_copy(
                    update={
                        "status": "failed",
                        "error": "verdict synthesis failed",
                        "temporal_flags": tflags,
                    }
                ),
                usage,
                completed_keys,
                warnings,
            )
        completed_keys.append(verdict_key)
        claim_status: Literal["completed", "partial"] = (
            "completed" if research.stop_reason in _COMPLETE_STOPS else "partial"
        )
        updated = record.model_copy(
            update={
                "temporal_flags": tflags,
                "verification": verdict_out.output.result,
                "status": claim_status,
            }
        )
        return updated, usage, completed_keys, warnings

    def _challenge_fn(
        self,
        request: InvestigationRequest,
        claim: Claim,
        plan: ClaimPlan | None,
        as_of: date,
    ) -> Callable[[ResearchOutput], bool] | None:
        if request.challenge_mode == "off":
            return None
        if request.challenge_mode == "always":
            return lambda _out: True

        def _should(output: ResearchOutput) -> bool:
            if claim.impact.value == "high" or request.profile == "deep":
                return True
            copies = {o.group_id for o in output.origins if o.copy_of_input}
            independent = [o for o in output.origins if not o.copy_of_input]
            from meridian.synthesis import ResearchFacts, build_verification

            provisional = build_verification(
                claim,
                output.evidence,
                ResearchFacts(
                    origins_read=len(independent),
                    complete=output.stop_reason in _COMPLETE_STOPS,
                    circular_origin_ids=frozenset(o.group_id for o in independent if o.circular),
                ),
                now=self._clock.now(),
                policy=self._policy,
                plan_coverage=_plan_coverage(plan, output),
                excluded_evidence_ids=[
                    e.evidence_id for e in output.evidence if e.origin_group_id in copies
                ],
            )
            return provisional.label in _CHALLENGED_LABELS or (
                provisional.strength.support_mass > 0 and provisional.strength.refute_mass > 0
            )

        return _should
