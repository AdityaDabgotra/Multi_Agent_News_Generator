"""SQLite case-file & append-only audit persistence (mirrors DATA_AND_DATABASE_DESIGN.md)."""

from __future__ import annotations

import json
import sqlite3
from datetime import UTC, datetime
from pathlib import Path
from typing import Any
from uuid import UUID

from meridian.core.clock import Clock, SystemClock
from meridian.schemas import Claim, GeneratedArticle, MeridianModel, VerificationResult


class AuditEntry(MeridianModel):
    audit_id: int
    at: str
    actor_kind: str
    actor_id: str
    action: str
    object_type: str
    object_id: str
    details: dict[str, Any]


class InvestigationSummary(MeridianModel):
    investigation_id: UUID
    stage: str
    profile: str
    article_url: str | None
    created_at: str
    updated_at: str


_DDL = """
CREATE TABLE IF NOT EXISTS investigations (
    investigation_id TEXT PRIMARY KEY,
    stage TEXT NOT NULL,
    profile TEXT NOT NULL,
    article_url TEXT,
    article_date TEXT NOT NULL,
    checkpoint_json TEXT NOT NULL,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS claims (
    claim_id TEXT PRIMARY KEY,
    investigation_id TEXT NOT NULL,
    claim_version INTEGER NOT NULL,
    claim_json TEXT NOT NULL,
    FOREIGN KEY (investigation_id) REFERENCES investigations(investigation_id)
);

CREATE TABLE IF NOT EXISTS verifications (
    verification_id TEXT PRIMARY KEY,
    claim_id TEXT NOT NULL,
    claim_version INTEGER NOT NULL,
    label TEXT NOT NULL,
    rule_id TEXT NOT NULL,
    result_json TEXT NOT NULL,
    computed_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS generated_articles (
    article_id TEXT NOT NULL,
    version INTEGER NOT NULL,
    investigation_id TEXT,
    status TEXT NOT NULL,
    headline TEXT NOT NULL,
    article_json TEXT NOT NULL,
    created_at TEXT NOT NULL,
    PRIMARY KEY (article_id, version)
);

CREATE TABLE IF NOT EXISTS audit_log (
    audit_id INTEGER PRIMARY KEY AUTOINCREMENT,
    at TEXT NOT NULL,
    actor_kind TEXT NOT NULL,
    actor_id TEXT NOT NULL,
    action TEXT NOT NULL,
    object_type TEXT NOT NULL,
    object_id TEXT NOT NULL,
    details_json TEXT NOT NULL
);

CREATE TRIGGER IF NOT EXISTS audit_log_no_update
BEFORE UPDATE ON audit_log
BEGIN
    SELECT RAISE(ABORT, 'audit_log is append-only');
END;

CREATE TRIGGER IF NOT EXISTS audit_log_no_delete
BEFORE DELETE ON audit_log
BEGIN
    SELECT RAISE(ABORT, 'audit_log is append-only');
END;
"""


class SqliteCaseStore:
    """Durable SQLite store for investigations, claims, verifications, articles, and audit log."""

    def __init__(self, path: str | Path, *, clock: Clock | None = None) -> None:
        self._path = Path(path)
        if str(path) != ":memory:":
            self._path.parent.mkdir(parents=True, exist_ok=True)
        self._clock = clock or SystemClock()
        self._conn = sqlite3.connect(str(self._path))
        self._conn.execute("PRAGMA foreign_keys = ON;")
        self._conn.executescript(_DDL)
        self._conn.commit()

    def close(self) -> None:
        self._conn.close()

    def save_investigation_payload(
        self,
        *,
        investigation_id: UUID,
        stage: str,
        profile: str,
        article_url: str | None,
        article_date: datetime,
        checkpoint_json: str,
        created_at: datetime,
        updated_at: datetime,
    ) -> None:
        self._conn.execute(
            """
            INSERT INTO investigations (
                investigation_id, stage, profile, article_url, article_date,
                checkpoint_json, created_at, updated_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?)
            ON CONFLICT(investigation_id) DO UPDATE SET
                stage = excluded.stage,
                profile = excluded.profile,
                article_url = excluded.article_url,
                article_date = excluded.article_date,
                checkpoint_json = excluded.checkpoint_json,
                updated_at = excluded.updated_at
            """,
            (
                str(investigation_id),
                stage,
                profile,
                article_url,
                article_date.astimezone(UTC).isoformat(),
                checkpoint_json,
                created_at.astimezone(UTC).isoformat(),
                updated_at.astimezone(UTC).isoformat(),
            ),
        )
        self._conn.commit()

    def load_investigation_json(self, investigation_id: UUID) -> str | None:
        row = self._conn.execute(
            "SELECT checkpoint_json FROM investigations WHERE investigation_id = ?",
            (str(investigation_id),),
        ).fetchone()
        return str(row[0]) if row is not None else None

    def list_investigations(self, *, limit: int = 50) -> list[InvestigationSummary]:
        rows = self._conn.execute(
            """
            SELECT investigation_id, stage, profile, article_url, created_at, updated_at
            FROM investigations
            ORDER BY updated_at DESC
            LIMIT ?
            """,
            (limit,),
        ).fetchall()
        return [
            InvestigationSummary(
                investigation_id=UUID(r[0]),
                stage=r[1],
                profile=r[2],
                article_url=r[3],
                created_at=r[4],
                updated_at=r[5],
            )
            for r in rows
        ]

    def save_claim(self, claim: Claim, *, investigation_id: UUID) -> None:
        self._conn.execute(
            """
            INSERT INTO claims (claim_id, investigation_id, claim_version, claim_json)
            VALUES (?, ?, ?, ?)
            ON CONFLICT(claim_id) DO UPDATE SET
                claim_version = excluded.claim_version,
                claim_json = excluded.claim_json
            """,
            (
                str(claim.claim_id),
                str(investigation_id),
                claim.claim_version,
                claim.model_dump_json(),
            ),
        )
        self._conn.commit()

    def load_claims(self, investigation_id: UUID) -> list[Claim]:
        rows = self._conn.execute(
            "SELECT claim_json FROM claims WHERE investigation_id = ?",
            (str(investigation_id),),
        ).fetchall()
        return [Claim.model_validate_json(r[0]) for r in rows]

    def save_verification(self, result: VerificationResult) -> None:
        self._conn.execute(
            """
            INSERT INTO verifications (
                verification_id, claim_id, claim_version, label, rule_id, result_json, computed_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?)
            ON CONFLICT(verification_id) DO NOTHING
            """,
            (
                str(result.verification_id),
                str(result.claim_id),
                result.claim_version,
                result.label.value,
                result.rule_id,
                result.model_dump_json(),
                result.computed_at.astimezone(UTC).isoformat(),
            ),
        )
        self._conn.commit()

    def load_verifications(self, claim_id: UUID) -> list[VerificationResult]:
        rows = self._conn.execute(
            """
            SELECT result_json FROM verifications
            WHERE claim_id = ?
            ORDER BY claim_version ASC, computed_at ASC
            """,
            (str(claim_id),),
        ).fetchall()
        return [VerificationResult.model_validate_json(r[0]) for r in rows]

    def save_article(
        self,
        article: GeneratedArticle,
        *,
        investigation_id: UUID | None = None,
        actor_kind: str = "agent",
        actor_id: str = "A12",
    ) -> None:
        self._conn.execute(
            """
            INSERT INTO generated_articles (
                article_id, version, investigation_id, status, headline, article_json, created_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?)
            ON CONFLICT(article_id, version) DO UPDATE SET
                status = excluded.status,
                headline = excluded.headline,
                article_json = excluded.article_json
            """,
            (
                str(article.article_id),
                article.version,
                str(investigation_id) if investigation_id else None,
                article.status,
                article.headline,
                article.model_dump_json(),
                article.created_at.astimezone(UTC).isoformat(),
            ),
        )
        self._conn.commit()
        self.append_audit(
            actor_kind=actor_kind,
            actor_id=actor_id,
            action=f"article_saved:{article.status}",
            object_type="generated_article",
            object_id=f"{article.article_id}:v{article.version}",
            details={"headline": article.headline, "genre": article.genre},
        )

    def load_article(
        self, article_id: UUID, *, version: int | None = None
    ) -> GeneratedArticle | None:
        if version is not None:
            row = self._conn.execute(
                "SELECT article_json FROM generated_articles WHERE article_id = ? AND version = ?",
                (str(article_id), version),
            ).fetchone()
        else:
            row = self._conn.execute(
                """
                SELECT article_json FROM generated_articles
                WHERE article_id = ?
                ORDER BY version DESC LIMIT 1
                """,
                (str(article_id),),
            ).fetchone()
        return GeneratedArticle.model_validate_json(row[0]) if row is not None else None

    def append_audit(
        self,
        *,
        actor_kind: str,
        actor_id: str,
        action: str,
        object_type: str,
        object_id: str,
        details: dict[str, Any] | None = None,
    ) -> int:
        cur = self._conn.execute(
            """
            INSERT INTO audit_log (
                at, actor_kind, actor_id, action, object_type, object_id, details_json
            )
            VALUES (?, ?, ?, ?, ?, ?, ?)
            """,
            (
                self._clock.now().astimezone(UTC).isoformat(),
                actor_kind,
                actor_id,
                action,
                object_type,
                object_id,
                json.dumps(details or {}, sort_keys=True),
            ),
        )
        self._conn.commit()
        return int(cur.lastrowid or 0)

    def list_audit(self, *, limit: int = 100) -> list[AuditEntry]:
        rows = self._conn.execute(
            """
            SELECT audit_id, at, actor_kind, actor_id, action, object_type, object_id, details_json
            FROM audit_log
            ORDER BY audit_id DESC
            LIMIT ?
            """,
            (limit,),
        ).fetchall()
        return [
            AuditEntry(
                audit_id=int(r[0]),
                at=r[1],
                actor_kind=r[2],
                actor_id=r[3],
                action=r[4],
                object_type=r[5],
                object_id=r[6],
                details=json.loads(r[7]),
            )
            for r in rows
        ]
