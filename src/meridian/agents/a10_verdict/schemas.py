"""Schemas for A10 Verdict Synthesizer."""

from __future__ import annotations

from typing import Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field

from meridian.schemas import (
    AdversarialOutcome,
    Claim,
    Evidence,
    Label,
    MeridianModel,
    SourceType,
    TemporalFlag,
    VerificationResult,
)
from meridian.verification import VerificationPolicy


class RawVerdictJustification(BaseModel):
    """LLM-facing schema for verdict_justify@1."""

    model_config = ConfigDict(extra="ignore")

    justification: str = ""
    missing_information: list[str] = Field(default_factory=list)


class VerdictInput(MeridianModel):
    claim: Claim
    evidence: list[Evidence] = Field(default_factory=list)
    origins_read: int = Field(default=0, ge=0)
    complete: bool = True
    circular_origin_ids: list[UUID] = Field(default_factory=list)
    plan_coverage: float | None = Field(default=None, ge=0.0, le=1.0)
    adversarial: AdversarialOutcome = AdversarialOutcome.NOT_RUN
    adversarial_queries: list[str] = Field(default_factory=list)
    temporal_flags: list[TemporalFlag] = Field(default_factory=list)
    scope_mismatch: bool = False
    excluded_evidence_ids: list[UUID] = Field(default_factory=list)
    reliability: dict[SourceType, float] | None = None
    policy: VerificationPolicy | None = None
    atom_results: list[VerificationResult] = Field(default_factory=list)
    deterministic_only: bool = False


class VerdictOutput(MeridianModel):
    result: VerificationResult
    justification_source: Literal["llm", "deterministic"]
    aggregated_label: Label | None = None
