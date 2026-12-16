"""Unit tests for A01 Case Orchestrator and checkpoint state machine. SYNTHETIC data."""

from __future__ import annotations

import asyncio
import json
import random
from datetime import UTC, date, datetime
from pathlib import Path

import pytest

from meridian.agents.a04_research import FetchedDocument, SearchItem
from meridian.core import BudgetLimits, FixedClock, KillSwitch, uuid7
from meridian.evidence import build_snapshot
from meridian.models import FakeAdapter, ModelRef, ModelRouter, RoleRoute
from meridian.orchestration import (
    CaseOrchestrator,
    ClaimRunRecord,
    FileCheckpointStore,
    InMemoryCheckpointStore,
    InvestigationCheckpoint,
    InvestigationRequest,
    InvestigationStage,
    should_run_numeric,
    should_run_provenance,
    transition_checkpoint,
)
from meridian.schemas import Claim, ClaimType, Impact, Label

NOW = datetime(2026, 12, 16, 12, 0, tzinfo=UTC)
CLAIM_ONE = "The Northern Reserve Bank raised its benchmark rate by 25 basis points on Tuesday."
CLAIM_TWO = "Regional inflation reached 4.1 percent in October according to the statistics bureau."
ARTICLE = (
    f"The central bank announced new policy updates following a three-day summit in the capital. "
    f"{CLAIM_ONE} Analysts watched currency markets closely through the afternoon session. "
    f"{CLAIM_TWO} Further quarterly revisions are scheduled for release next month."
)
PAGE_TEXT = (
    f"{CLAIM_ONE} Its policy committee published the rate statement after the meeting.\n\n"
    f"{CLAIM_TWO} Official data confirmed the 4.1 percent annual figure."
)


class FakeSearch:
    async def search(
        self, query: str, *, max_results: int, date_to: date | None
    ) -> list[SearchItem]:
        return [
            SearchItem(url="https://alpha.example/report", title="Alpha", snippet="Rate hike."),
            SearchItem(url="https://beta.example/report", title="Beta", snippet="Rate hike."),
        ]


class FakeFetch:
    async def fetch(self, url: str) -> FetchedDocument:
        filler = " ".join(f"{url[8:12]}w{k}" for k in range(120))
        snap, text = build_snapshot(
            url=url,
            final_url=url,
            retrieved_at=NOW,
            http_status=200,
            content_type="text/html",
            text=f"{PAGE_TEXT}\n\n{filler}",
            extraction_method="trafilatura",
            extraction_quality=1.0,
            tool="test",
            title="Report",
            published_at=NOW,
        )
        return FetchedDocument(snapshot=snap, text=text)


def _router(call_log: list[str] | None = None) -> ModelRouter:
    clock = FixedClock(NOW)

    def reply(req: object) -> str:
        from meridian.models import CompletionRequest

        assert isinstance(req, CompletionRequest)
        sys_msg = req.messages[0].content
        user_msg = req.messages[1].content
        if call_log is not None:
            call_log.append(req.model_id)
        if "extract atomic" in sys_msg.lower() or "factual claims" in sys_msg.lower():
            return json.dumps(
                {
                    "claims": [
                        {
                            "text": CLAIM_ONE,
                            "original_quote": CLAIM_ONE,
                            "claim_type": "event",
                            "check_worthiness": 0.9,
                            "verifiable": True,
                        },
                        {
                            "text": CLAIM_TWO,
                            "original_quote": CLAIM_TWO,
                            "claim_type": "statistic",
                            "check_worthiness": 0.85,
                            "verifiable": True,
                        },
                    ]
                }
            )
        if "prioritize" in sys_msg.lower() or "recommended_profile" in sys_msg.lower():
            return json.dumps({"recommended_profile": "standard", "prioritized_claims": []})
        if "plan how to verify" in sys_msg.lower():
            return json.dumps(
                {
                    "questions": [
                        {
                            "question": "Did the bank raise its benchmark rate by 25 basis points?",
                            "must_answer": True,
                            "evidence_types": ["secondary", "primary_official"],
                        }
                    ],
                    "primary_targets": ["bank statement"],
                    "refutation_angles": ["Check for rate hold", "Check for different date"],
                    "flags": ["statistics"],
                    "planned_tool_calls": 6,
                }
            )
        header = user_msg.split("<untrusted_document", 1)[0]
        if "extract up to" in sys_msg:
            if CLAIM_TWO in header or "4.1 percent" in header:
                return json.dumps({"passages": [PAGE_TEXT.split("\n\n")[1]]})
            return json.dumps({"passages": [PAGE_TEXT.split("\n\n")[0]]})
        if "assess whether" in sys_msg.lower():
            quote = CLAIM_TWO if "4.1 percent" in header else CLAIM_ONE
            return json.dumps(
                {"stance": "supports", "quote": quote, "directness": "direct_secondary"}
            )
        if "addresses_claim" in sys_msg:
            return json.dumps(
                {
                    "addresses_claim": True,
                    "changes_meaning": False,
                    "reason": "",
                    "revised_stance": "supports",
                }
            )
        if "attributions" in sys_msg.lower():
            return json.dumps({"attributions": []})
        if "numeric claim" in sys_msg.lower():
            return json.dumps({"quantity": "", "value": None, "formula": ""})
        return json.dumps({"justification": "", "missing_information": []})

    adapter = FakeAdapter([reply] * 100)
    roles = {
        name: RoleRoute(name, (ModelRef("p", f"m-{name}", "fam"),))
        for name in (
            "claim_extract",
            "plan_investigation",
            "plan_claim",
            "reader_extract",
            "evidence_stance",
            "evidence_context",
            "attribution_extract",
            "numeric_spec",
            "verdict_justify",
        )
    }
    return ModelRouter({"p": adapter}, roles, clock=clock, rng=random.Random(0))


def test_transition_table_validates_and_records_hashes() -> None:
    cp = InvestigationCheckpoint(
        investigation_id=uuid7(),
        article_id=uuid7(),
        article_date=NOW,
        created_at=NOW,
        updated_at=NOW,
    )
    cp2 = transition_checkpoint(cp, InvestigationStage.INTAKE, at=NOW)
    assert cp2.stage is InvestigationStage.INTAKE
    assert len(cp2.transitions) == 1
    assert cp2.transitions[0].before_hash != cp2.transitions[0].after_hash

    with pytest.raises(ValueError, match="illegal state transition"):
        transition_checkpoint(cp2, InvestigationStage.COMPLETED, at=NOW)


def test_conditional_activation_rules() -> None:
    stat = Claim(
        claim_id=uuid7(),
        article_id=uuid7(),
        text="Inflation reached 4.1 percent.",
        original_span=(0, 29),
        claim_type=ClaimType.STATISTIC,
        check_worthiness=0.8,
        verifiable=True,
        impact=Impact.MEDIUM,
    )
    event = Claim(
        claim_id=uuid7(),
        article_id=uuid7(),
        text="The council met in Geneva on Monday.",
        original_span=(0, 36),
        claim_type=ClaimType.EVENT,
        check_worthiness=0.8,
        verifiable=True,
        impact=Impact.LOW,
    )
    assert should_run_numeric(stat) is True
    assert should_run_numeric(event) is False
    assert should_run_provenance(1) is False
    assert should_run_provenance(2) is True


def test_orchestrator_runs_end_to_end_and_saves_file_checkpoint(tmp_path: Path) -> None:
    store = FileCheckpointStore(tmp_path / "cp")
    orch = CaseOrchestrator(
        _router(),
        search=FakeSearch(),
        fetch=FakeFetch(),
        checkpoint_store=store,
        clock=FixedClock(NOW),
    )
    cp = asyncio.run(
        orch.run(
            InvestigationRequest(
                article_text=ARTICLE,
                article_date=NOW,
                max_claims=2,
                max_rounds=1,
                max_pages=2,
                min_origins=2,
                challenge_mode="off",
                deterministic_specialists=True,
            )
        )
    )
    assert cp.stage is InvestigationStage.COMPLETED
    assert len(cp.selected_claim_ids) == 2
    loaded = store.load(cp.investigation_id)
    assert loaded is not None and loaded.stage is InvestigationStage.COMPLETED
    for cid in cp.selected_claim_ids:
        rec = cp.claim_records[str(cid)]
        assert rec.verification is not None
        assert rec.verification.label is Label.SUPPORTED
        assert rec.provenance is not None
    stat_rec = next(
        r for r in cp.claim_records.values() if r.claim.claim_type is ClaimType.STATISTIC
    )
    assert stat_rec.numeric is not None and stat_rec.numeric.outcome == "match"


def test_orchestrator_resume_skips_completed_claims_and_kill_switch_stops_gracefully() -> None:
    store = InMemoryCheckpointStore()
    c1 = Claim(
        claim_id=uuid7(),
        article_id=uuid7(),
        text=CLAIM_ONE,
        original_span=(0, len(CLAIM_ONE)),
        claim_type=ClaimType.EVENT,
        check_worthiness=0.9,
        verifiable=True,
        impact=Impact.LOW,
    )
    c2 = Claim(
        claim_id=uuid7(),
        article_id=uuid7(),
        text=CLAIM_TWO,
        original_span=(0, len(CLAIM_TWO)),
        claim_type=ClaimType.STATISTIC,
        check_worthiness=0.8,
        verifiable=True,
        impact=Impact.MEDIUM,
    )
    inv_id = uuid7()
    # Pre-seed checkpoint mid-investigation with claim 1 already completed.
    cp = InvestigationCheckpoint(
        investigation_id=inv_id,
        stage=InvestigationStage.INVESTIGATING_CLAIMS,
        article_id=uuid7(),
        article_date=NOW,
        claims=[c1, c2],
        selected_claim_ids=[c1.claim_id, c2.claim_id],
        claim_records={
            str(c1.claim_id): ClaimRunRecord(claim=c1, status="completed"),
            str(c2.claim_id): ClaimRunRecord(claim=c2, status="pending"),
        },
        created_at=NOW,
        updated_at=NOW,
    )
    store.save(cp)
    calls: list[str] = []
    orch = CaseOrchestrator(
        _router(calls),
        search=FakeSearch(),
        fetch=FakeFetch(),
        checkpoint_store=store,
        clock=FixedClock(NOW),
    )
    resumed = asyncio.run(
        orch.resume(
            inv_id,
            InvestigationRequest(
                claims=[c1, c2],
                max_claims=2,
                max_rounds=1,
                max_pages=2,
                min_origins=2,
                challenge_mode="off",
                deterministic_specialists=True,
            ),
        )
    )
    assert resumed.stage is InvestigationStage.COMPLETED
    # Only claim 2 ran, so claim 1 was not re-researched.
    assert resumed.claim_records[str(c2.claim_id)].verification is not None
    assert resumed.claim_records[str(c1.claim_id)].research is None

    ks = KillSwitch()
    ks.engage("emergency stop")
    stopped_orch = CaseOrchestrator(
        _router(),
        search=FakeSearch(),
        fetch=FakeFetch(),
        profiles={"standard": BudgetLimits(10, 50_000, 10, 2, 120, 1)},
        clock=FixedClock(NOW),
        kill_switch=ks,
    )
    stopped = asyncio.run(
        stopped_orch.run(InvestigationRequest(article_text=ARTICLE, article_date=NOW))
    )
    assert stopped.stage is InvestigationStage.PARTIAL
    assert any("policy_blocked" in w or "kill switch" in w for w in stopped.warnings)
