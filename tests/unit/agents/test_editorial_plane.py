"""Unit tests for Editorial Plane (A12 Writer, A13 Neutrality, A14 Citation, A15 Gate)."""

from __future__ import annotations

import asyncio
import json
import random
from datetime import UTC, datetime

import pytest

from meridian.agents import AgentContext
from meridian.agents.a12_writer import (
    PROMPTS_DIR as WRITER_PROMPTS,
)
from meridian.agents.a12_writer import (
    LedgerEntry,
    StoryWriterAgent,
    WriterInput,
)
from meridian.agents.a13_neutrality import (
    PROMPTS_DIR as NEUTRALITY_PROMPTS,
)
from meridian.agents.a13_neutrality import (
    NeutralityAuditInput,
    NeutralityAuditorAgent,
)
from meridian.agents.a14_citation_verifier import (
    PROMPTS_DIR as CITATION_PROMPTS,
)
from meridian.agents.a14_citation_verifier import (
    CitationVerifierAgent,
    CitationVerifyInput,
)
from meridian.agents.a15_editorial_gate import (
    EditorialGateInput,
    apply_human_decision,
    evaluate_release_gate,
)
from meridian.core import BudgetGovernor, BudgetLimits, FixedClock, uuid7
from meridian.models import FakeAdapter, ModelRef, ModelRouter, RoleRoute
from meridian.orchestration import run_editorial_pipeline
from meridian.prompting import PromptRegistry
from meridian.schemas import (
    AdversarialOutcome,
    AgentTask,
    ArticleSentence,
    BudgetSlice,
    Claim,
    ClaimType,
    ConfidenceMeta,
    Directness,
    Evidence,
    EvidenceStrength,
    GeneratedArticle,
    Impact,
    Label,
    SourceType,
    Stance,
    VerificationResult,
)

NOW = datetime(2026, 12, 16, 12, 0, tzinfo=UTC)


def _entry(
    text: str,
    label: Label = Label.SUPPORTED,
    impact: Impact = Impact.MEDIUM,
    quote: str | None = None,
) -> LedgerEntry:
    cid = uuid7()
    ev_text = quote or text
    ev = Evidence(
        evidence_id=uuid7(),
        claim_ids=[cid],
        source_id=uuid7(),
        article_id=None,
        url="https://news.example/story",
        publisher="news.example",
        author=None,
        published_at=NOW,
        retrieved_at=NOW,
        snapshot_ref="sha256:abc",
        snapshot_sha256="a" * 64,
        excerpt=ev_text,
        excerpt_char_start=0,
        excerpt_char_end=len(ev_text),
        evidence_type=SourceType.SECONDARY,
        directness=Directness.DIRECT_SECONDARY,
        stance=Stance.SUPPORTS if label is not Label.CONTRADICTED else Stance.REFUTES,
        stance_confidence=ConfidenceMeta(kind="rule_derived"),
        origin_group_id=uuid7(),
        credibility_profile_id=None,
        extraction_method="llm_quarantined",
        verification_status="quote_verified",
    )
    ver = VerificationResult(
        verification_id=uuid7(),
        claim_id=cid,
        label=label,
        rule_id="R5",
        strength=EvidenceStrength(
            support_mass=0.8,
            refute_mass=0.0,
            coverage=1.0,
            n_support_groups=2,
            n_refute_groups=0,
            has_primary_support=False,
            has_primary_refute=False,
        ),
        calibrated_probability=None,
        calibration_version=None,
        key_evidence_ids=[ev.evidence_id] if label is not Label.CONTRADICTED else [],
        refuting_evidence_ids=[ev.evidence_id] if label is Label.CONTRADICTED else [],
        missing_information=[],
        adversarial_queries=[],
        adversarial_outcome=AdversarialOutcome.NONE_FOUND,
        justification="Verified by independent outlets.",
        computed_at=NOW,
        claim_version=1,
        pipeline_version="meridian-0.1",
    )
    claim = Claim(
        claim_id=cid,
        article_id=uuid7(),
        text=text,
        original_span=(0, len(text)),
        claim_type=ClaimType.EVENT,
        check_worthiness=0.9,
        verifiable=True,
        impact=impact,
    )
    return LedgerEntry(claim=claim, verification=ver, evidence=[ev])


def _ctx(
    writer_replies: list[object] | None = None,
    judge_replies: list[object] | None = None,
    same_family: bool = False,
) -> AgentContext:
    clock = FixedClock(NOW)
    adapters: dict[str, FakeAdapter] = {
        "pw": FakeAdapter(writer_replies or []),
        "pj": FakeAdapter(judge_replies or []),
    }
    judge_fam = "fam_w" if same_family else "fam_j"
    routes = {
        "write_news": RoleRoute("write_news", (ModelRef("pw", "m-w", "fam_w"),)),
        "neutrality_audit": RoleRoute("neutrality_audit", (ModelRef("pj", "m-n", judge_fam),)),
        "citation_borderline": RoleRoute(
            "citation_borderline", (ModelRef("pj", "m-c", judge_fam),)
        ),
    }
    return AgentContext(
        router=ModelRouter(adapters, routes, clock=clock, rng=random.Random(0)),
        prompts=PromptRegistry(WRITER_PROMPTS, NEUTRALITY_PROMPTS, CITATION_PROMPTS),
        governor=BudgetGovernor(BudgetLimits(20, 100_000, 10, 2, 120), clock=clock),
        clock=clock,
    )


def _task(agent_id: str) -> AgentTask:
    return AgentTask(
        task_id=uuid7(),
        investigation_id=uuid7(),
        agent_id=agent_id,
        agent_version="0.1.0",
        prompt_version="v1",
        objective="editorial check",
        budget=BudgetSlice(
            max_llm_calls=10, max_tokens=50_000, max_tool_calls=0, deadline=NOW, max_depth=2
        ),
        idempotency_key=f"ed-{uuid7()}",
        created_at=NOW,
    )


def test_writer_refuses_when_supported_claims_below_threshold() -> None:
    thin = [_entry("Claim one is unverified.", label=Label.UNVERIFIED)]
    out = asyncio.run(
        StoryWriterAgent().execute(
            _task("A12"),
            WriterInput(ledger=thin, min_supported_claims=1, deterministic_only=True),
            _ctx(),
        )
    )
    assert out.output is not None
    assert out.output.refused is True and out.output.article is None


def test_citation_verifier_catches_fabricated_quotes_numbers_and_incompatible_labels() -> None:
    e_sup = _entry(
        "The central bank raised its rate by 25 basis points.",
        quote="The central bank raised its rate by 25 basis points.",
    )
    e_con = _entry(
        "The governor resigned on Monday.",
        label=Label.CONTRADICTED,
        quote="Officials confirmed the governor did not resign.",
    )
    bad_article = GeneratedArticle(
        article_id=uuid7(),
        version=1,
        genre="news",
        headline="Central Bank Rate Decision",
        sentences=[
            ArticleSentence(
                index=0,
                text='The bank raised rates by 50 basis points and said "emergency hike forever".',
                kind="claim",
                claim_ids=[e_sup.claim.claim_id],
                evidence_ids=[e_sup.evidence[0].evidence_id],
            ),
            ArticleSentence(
                index=1,
                text="The governor resigned on Monday.",
                kind="claim",
                claim_ids=[e_con.claim.claim_id],
                evidence_ids=[e_con.evidence[0].evidence_id],
            ),
        ],
        status="draft",
        created_at=NOW,
    )
    res = asyncio.run(
        CitationVerifierAgent().execute(
            _task("A14"),
            CitationVerifyInput(
                article=bad_article, ledger=[e_sup, e_con], deterministic_only=True
            ),
            _ctx(),
        )
    )
    assert res.output is not None
    assert res.output.passed is False
    assert "fabricated_quote" in res.output.sentence_checks[0].reasons
    assert "number_mismatch" in res.output.sentence_checks[0].reasons
    assert "label_incompatible" in res.output.sentence_checks[1].reasons


def test_neutrality_auditor_flags_loaded_terms_and_enforces_different_family() -> None:
    entry = _entry("Inflation fell to 3.1 percent in November.")
    article = GeneratedArticle(
        article_id=uuid7(),
        version=1,
        genre="news",
        headline="Shocking Inflation Drop",
        sentences=[
            ArticleSentence(
                index=0,
                text="Inflation undeniably fell to 3.1 percent in November.",
                kind="claim",
                claim_ids=[entry.claim.claim_id],
                evidence_ids=[entry.evidence[0].evidence_id],
            )
        ],
        status="draft",
        created_at=NOW,
    )
    # Same family as writer -> LLM judge skipped cleanly; rules still run.
    res = asyncio.run(
        NeutralityAuditorAgent().execute(
            _task("A13"),
            NeutralityAuditInput(article=article, ledger=[entry], writer_family="fam_w"),
            _ctx(same_family=True),
        )
    )
    assert res.output is not None
    assert res.output.passed is False
    assert res.output.high_severity_count == 1
    assert any("outside writer family" in w for w in res.result.warnings)


def test_editorial_gate_and_human_review_transitions() -> None:
    entry = _entry("Vaccine trial showed 90 percent efficacy.", impact=Impact.HIGH)
    w_out = asyncio.run(
        StoryWriterAgent().execute(
            _task("A12"),
            WriterInput(ledger=[entry], min_supported_claims=1, deterministic_only=True),
            _ctx(),
        )
    ).output
    assert w_out is not None and w_out.article is not None
    c_out = asyncio.run(
        CitationVerifierAgent().execute(
            _task("A14"),
            CitationVerifyInput(article=w_out.article, ledger=[entry], deterministic_only=True),
            _ctx(),
        )
    ).output
    n_out = asyncio.run(
        NeutralityAuditorAgent().execute(
            _task("A13"),
            NeutralityAuditInput(article=w_out.article, ledger=[entry], deterministic_only=True),
            _ctx(),
        )
    ).output
    assert c_out is not None and c_out.passed is True
    assert n_out is not None and n_out.passed is True

    record = evaluate_release_gate(
        EditorialGateInput(
            article=w_out.article,
            ledger=[entry],
            citation_audit=c_out,
            neutrality_audit=n_out,
            publish_requires_human=False,  # HIGH-impact claim still forces pending_human!
        ),
        now=NOW,
    )
    assert record.decision == "pending_human" and record.packet is not None
    approved = apply_human_decision(
        record, decision="approve", reviewer="editor@meridian.local", note="verified", at=NOW
    )
    assert approved.decision == "approved" and approved.article.status == "approved"
    with pytest.raises(ValueError, match="cannot apply human decision"):
        apply_human_decision(approved, decision="reject", reviewer="editor@meridian.local")


def test_editorial_pipeline_revises_failing_llm_draft_automatically() -> None:
    entry = _entry("Central bank raised rates by 25 basis points.")
    bad_draft = json.dumps(
        {
            "headline": "Rate Hike",
            "sentences": [
                {
                    "text": "Central bank raised rates by 99 basis points.",
                    "kind": "claim",
                    "claim_ids": [str(entry.claim.claim_id)],
                    "evidence_ids": [str(entry.evidence[0].evidence_id)],
                }
            ],
            "unknowns": [],
        }
    )
    good_draft = json.dumps(
        {
            "headline": "Central Bank Raises Rates by 25 Basis Points",
            "sentences": [
                {
                    "text": "The central bank raised rates by 25 basis points.",
                    "kind": "claim",
                    "claim_ids": [str(entry.claim.claim_id)],
                    "evidence_ids": [str(entry.evidence[0].evidence_id)],
                }
            ],
            "unknowns": [],
        }
    )
    ctx = _ctx(
        writer_replies=[bad_draft, good_draft],
        judge_replies=[
            json.dumps({"issues": []}),  # A13 rev 0
            json.dumps({"issues": []}),  # A13 rev 1
        ],
    )
    res = asyncio.run(
        run_editorial_pipeline(
            [entry],
            ctx.router,
            min_supported_claims=1,
            publish_requires_human=True,
            max_revisions=2,
            clock=FixedClock(NOW),
        )
    )
    assert res.refused is False
    assert res.revisions == 1
    assert res.gate is not None and res.gate.decision == "pending_human"
