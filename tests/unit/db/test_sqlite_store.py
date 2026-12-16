"""Unit tests for SqliteCaseStore persistence and append-only audit log."""

from __future__ import annotations

import sqlite3
from datetime import UTC, datetime
from pathlib import Path

import pytest

from meridian.core import FixedClock, uuid7
from meridian.db import SqliteCaseStore
from meridian.schemas import (
    AdversarialOutcome,
    ArticleSentence,
    Claim,
    ClaimType,
    EvidenceStrength,
    GeneratedArticle,
    Impact,
    Label,
    VerificationResult,
)

NOW = datetime(2026, 12, 16, 12, 0, tzinfo=UTC)


def test_sqlite_case_store_round_trips_and_enforces_append_only_audit(tmp_path: Path) -> None:
    db_file = tmp_path / "case.db"
    store = SqliteCaseStore(db_file, clock=FixedClock(NOW))
    try:
        inv_id = uuid7()
        store.save_investigation_payload(
            investigation_id=inv_id,
            stage="completed",
            profile="standard",
            article_url="https://news.example/story",
            article_date=NOW,
            checkpoint_json='{"ok": true}',
            created_at=NOW,
            updated_at=NOW,
        )
        assert store.load_investigation_json(inv_id) == '{"ok": true}'
        assert len(store.list_investigations()) == 1

        claim = Claim(
            claim_id=uuid7(),
            article_id=uuid7(),
            text="The central bank raised its benchmark rate by 25 basis points.",
            original_span=(0, 60),
            claim_type=ClaimType.EVENT,
            check_worthiness=0.9,
            verifiable=True,
            impact=Impact.MEDIUM,
        )
        store.save_claim(claim, investigation_id=inv_id)
        assert store.load_claims(inv_id) == [claim]

        ver = VerificationResult(
            verification_id=uuid7(),
            claim_id=claim.claim_id,
            label=Label.SUPPORTED,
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
            key_evidence_ids=[],
            refuting_evidence_ids=[],
            missing_information=[],
            adversarial_queries=[],
            adversarial_outcome=AdversarialOutcome.NONE_FOUND,
            justification="Supported.",
            computed_at=NOW,
            claim_version=1,
            pipeline_version="meridian-0.1",
        )
        store.save_verification(ver)
        assert store.load_verifications(claim.claim_id) == [ver]

        article = GeneratedArticle(
            article_id=uuid7(),
            version=1,
            genre="news",
            headline="Central Bank Rate Hike",
            sentences=[
                ArticleSentence(
                    index=0,
                    text=claim.text,
                    kind="claim",
                    claim_ids=[claim.claim_id],
                    evidence_ids=[],
                )
            ],
            status="pending_human",
            created_at=NOW,
        )
        store.save_article(article, investigation_id=inv_id)
        assert store.load_article(article.article_id) == article

        entries = store.list_audit()
        assert len(entries) == 1 and entries[0].action == "article_saved:pending_human"

        with pytest.raises(sqlite3.DatabaseError, match="append-only"):
            store._conn.execute("UPDATE audit_log SET action = 'tampered'")
        with pytest.raises(sqlite3.DatabaseError, match="append-only"):
            store._conn.execute("DELETE FROM audit_log")
    finally:
        store.close()
