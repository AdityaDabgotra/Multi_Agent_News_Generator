"""Deterministic state machine and checkpoint persistence for A01 Case Orchestrator."""

from __future__ import annotations

import os
import tempfile
from datetime import datetime
from enum import StrEnum
from pathlib import Path
from typing import Literal, Protocol
from uuid import UUID

from pydantic import Field

from meridian.agents.a02_planner.schemas import ClaimPlan, InvestigationPlan, ProfileName
from meridian.agents.a04_research.schemas import ResearchOutput
from meridian.agents.a06_provenance.schemas import ProvenanceOutput
from meridian.agents.a08_numeric.schemas import NumericCheckResult
from meridian.core.textutil import sha256_hex
from meridian.schemas import Claim, MeridianModel, TemporalFlag, Usage, VerificationResult


class InvestigationStage(StrEnum):
    CREATED = "created"
    INTAKE = "intake"
    EXTRACT_CLAIMS = "extract_claims"
    TRIAGE = "triage"
    PLAN_INVESTIGATION = "plan_investigation"
    INVESTIGATING_CLAIMS = "investigating_claims"
    COMPLETED = "completed"
    PARTIAL = "partial"
    FAILED = "failed"
    CANCELLED = "cancelled"


TERMINAL_STAGES: frozenset[InvestigationStage] = frozenset(
    {
        InvestigationStage.COMPLETED,
        InvestigationStage.PARTIAL,
        InvestigationStage.FAILED,
        InvestigationStage.CANCELLED,
    }
)

ALLOWED_TRANSITIONS: dict[InvestigationStage, frozenset[InvestigationStage]] = {
    InvestigationStage.CREATED: frozenset(
        {
            InvestigationStage.INTAKE,
            InvestigationStage.FAILED,
            InvestigationStage.CANCELLED,
        }
    ),
    InvestigationStage.INTAKE: frozenset(
        {
            InvestigationStage.EXTRACT_CLAIMS,
            InvestigationStage.TRIAGE,
            InvestigationStage.FAILED,
            InvestigationStage.CANCELLED,
        }
    ),
    InvestigationStage.EXTRACT_CLAIMS: frozenset(
        {
            InvestigationStage.TRIAGE,
            InvestigationStage.PARTIAL,
            InvestigationStage.FAILED,
            InvestigationStage.CANCELLED,
        }
    ),
    InvestigationStage.TRIAGE: frozenset(
        {
            InvestigationStage.PLAN_INVESTIGATION,
            InvestigationStage.INVESTIGATING_CLAIMS,
            InvestigationStage.COMPLETED,
            InvestigationStage.PARTIAL,
            InvestigationStage.FAILED,
            InvestigationStage.CANCELLED,
        }
    ),
    InvestigationStage.PLAN_INVESTIGATION: frozenset(
        {
            InvestigationStage.INVESTIGATING_CLAIMS,
            InvestigationStage.COMPLETED,
            InvestigationStage.PARTIAL,
            InvestigationStage.FAILED,
            InvestigationStage.CANCELLED,
        }
    ),
    InvestigationStage.INVESTIGATING_CLAIMS: frozenset(
        {
            InvestigationStage.COMPLETED,
            InvestigationStage.PARTIAL,
            InvestigationStage.FAILED,
            InvestigationStage.CANCELLED,
        }
    ),
    InvestigationStage.COMPLETED: frozenset(),
    InvestigationStage.PARTIAL: frozenset(),
    InvestigationStage.FAILED: frozenset(),
    InvestigationStage.CANCELLED: frozenset(),
}


class StateTransition(MeridianModel):
    from_stage: InvestigationStage
    to_stage: InvestigationStage
    at: datetime
    before_hash: str
    after_hash: str
    note: str = ""


class ClaimRunRecord(MeridianModel):
    claim: Claim
    plan: ClaimPlan | None = None
    research: ResearchOutput | None = None
    provenance: ProvenanceOutput | None = None
    numeric: NumericCheckResult | None = None
    temporal_flags: list[TemporalFlag] = Field(default_factory=list)
    verification: VerificationResult | None = None
    status: Literal["pending", "completed", "partial", "failed"] = "pending"
    error: str | None = None


class InvestigationCheckpoint(MeridianModel):
    investigation_id: UUID
    stage: InvestigationStage = InvestigationStage.CREATED
    profile: ProfileName = "standard"
    article_id: UUID
    article_text: str | None = None
    article_url: str | None = None
    article_date: datetime
    claims: list[Claim] = Field(default_factory=list)
    selected_claim_ids: list[UUID] = Field(default_factory=list)
    skipped_claims: list[str] = Field(default_factory=list)
    investigation_plan: InvestigationPlan | None = None
    claim_records: dict[str, ClaimRunRecord] = Field(default_factory=dict)
    completed_node_keys: list[str] = Field(default_factory=list)
    transitions: list[StateTransition] = Field(default_factory=list)
    usage: Usage = Field(default_factory=Usage)
    warnings: list[str] = Field(default_factory=list)
    created_at: datetime
    updated_at: datetime


def checkpoint_hash(checkpoint: InvestigationCheckpoint) -> str:
    """Deterministic hash of checkpoint state excluding transition log itself."""
    payload = checkpoint.model_copy(update={"transitions": [], "updated_at": checkpoint.created_at})
    return sha256_hex(payload.model_dump_json())


def transition_checkpoint(
    checkpoint: InvestigationCheckpoint,
    to_stage: InvestigationStage,
    *,
    at: datetime,
    note: str = "",
) -> InvestigationCheckpoint:
    """Validate and apply an explicit state transition, recording before/after hashes."""
    allowed = ALLOWED_TRANSITIONS[checkpoint.stage]
    if to_stage not in allowed:
        raise ValueError(f"illegal state transition: {checkpoint.stage.value} -> {to_stage.value}")
    before = checkpoint_hash(checkpoint)
    updated = checkpoint.model_copy(update={"stage": to_stage, "updated_at": at})
    after = checkpoint_hash(updated)
    record = StateTransition(
        from_stage=checkpoint.stage,
        to_stage=to_stage,
        at=at,
        before_hash=before,
        after_hash=after,
        note=note[:200],
    )
    return updated.model_copy(update={"transitions": [*checkpoint.transitions, record]})


class CheckpointStore(Protocol):
    def save(self, checkpoint: InvestigationCheckpoint) -> None: ...

    def load(self, investigation_id: UUID) -> InvestigationCheckpoint | None: ...

    def exists(self, investigation_id: UUID) -> bool: ...


class InMemoryCheckpointStore:
    def __init__(self) -> None:
        self._items: dict[UUID, str] = {}

    def save(self, checkpoint: InvestigationCheckpoint) -> None:
        self._items[checkpoint.investigation_id] = checkpoint.model_dump_json()

    def load(self, investigation_id: UUID) -> InvestigationCheckpoint | None:
        raw = self._items.get(investigation_id)
        if raw is None:
            return None
        return InvestigationCheckpoint.model_validate_json(raw)

    def exists(self, investigation_id: UUID) -> bool:
        return investigation_id in self._items


class FileCheckpointStore:
    """Atomic JSON checkpoint store keyed by investigation UUID."""

    def __init__(self, root: str | Path) -> None:
        self._root = Path(root)
        self._root.mkdir(parents=True, exist_ok=True)

    def _path_for(self, investigation_id: UUID) -> Path:
        return self._root / f"{investigation_id}.json"

    def save(self, checkpoint: InvestigationCheckpoint) -> None:
        target = self._path_for(checkpoint.investigation_id)
        payload = checkpoint.model_dump_json(indent=2)
        fd, tmp_name = tempfile.mkstemp(dir=self._root, prefix=f".{checkpoint.investigation_id}.")
        try:
            with os.fdopen(fd, "w", encoding="utf-8") as handle:
                handle.write(payload)
            os.replace(tmp_name, target)
        except Exception:
            if os.path.exists(tmp_name):
                os.unlink(tmp_name)
            raise

    def load(self, investigation_id: UUID) -> InvestigationCheckpoint | None:
        target = self._path_for(investigation_id)
        if not target.exists():
            return None
        return InvestigationCheckpoint.model_validate_json(target.read_text(encoding="utf-8"))

    def exists(self, investigation_id: UUID) -> bool:
        return self._path_for(investigation_id).exists()
