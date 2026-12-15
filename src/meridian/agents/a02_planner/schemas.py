"""Schemas for A02 Investigation and Claim Planner."""

from __future__ import annotations

from enum import StrEnum
from typing import Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field

from meridian.schemas import Claim, MeridianModel, SourceType

ProfileName = Literal["lightweight", "standard", "breaking", "deep"]
PlanSource = Literal["llm", "template"]


class PlanFlag(StrEnum):
    ORIGIN_TRACING = "origin_tracing"
    STATISTICS = "statistics"
    LEGAL = "legal"
    HEALTH = "health"
    GEOPOLITICAL = "geopolitical"
    QUOTE_CHECK = "quote_check"
    TEMPORAL = "temporal"


class VerificationQuestion(MeridianModel):
    question_id: str = Field(min_length=1, max_length=40)
    question: str = Field(min_length=5, max_length=300)
    must_answer: bool = True
    evidence_types: list[SourceType] = Field(min_length=1, max_length=5)


class ClaimPlan(MeridianModel):
    claim_id: UUID
    questions: list[VerificationQuestion] = Field(min_length=1, max_length=8)
    primary_targets: list[str] = Field(default_factory=list, max_length=8)
    refutation_angles: list[str] = Field(min_length=2, max_length=4)
    flags: list[PlanFlag] = Field(default_factory=list, max_length=7)
    planned_tool_calls: int = Field(ge=1)
    plan_source: PlanSource


class RawQuestion(BaseModel):
    model_config = ConfigDict(extra="ignore")

    question: str
    must_answer: bool = True
    evidence_types: list[SourceType] = Field(default_factory=list)


class RawClaimPlan(BaseModel):
    model_config = ConfigDict(extra="ignore")

    questions: list[RawQuestion] = Field(default_factory=list, max_length=12)
    primary_targets: list[str] = Field(default_factory=list)
    refutation_angles: list[str] = Field(default_factory=list)
    flags: list[PlanFlag] = Field(default_factory=list)
    planned_tool_calls: int | None = None


class ClaimPlanInput(MeridianModel):
    claim: Claim
    max_questions: int = Field(default=5, ge=1, le=8)
    max_tool_calls: int = Field(default=12, ge=1, le=200)
    use_template_only: bool = False
    prior_verdict_hint: str | None = Field(default=None, max_length=200)


class ClaimPlanOutput(MeridianModel):
    plan: ClaimPlan


class ClaimPriority(MeridianModel):
    claim_id: UUID
    priority: int = Field(ge=1)
    rationale: str = Field(min_length=1, max_length=200)


class InvestigationPlan(MeridianModel):
    recommended_profile: ProfileName
    prioritized_claims: list[ClaimPriority]
    notes: list[str] = Field(default_factory=list, max_length=10)
    plan_source: PlanSource


class RawClaimPriority(BaseModel):
    model_config = ConfigDict(extra="ignore")

    claim_id: str
    priority: int = Field(default=1, ge=1)
    rationale: str = "prioritized by verification value"


class RawInvestigationPlan(BaseModel):
    model_config = ConfigDict(extra="ignore")

    recommended_profile: ProfileName | None = None
    prioritized_claims: list[RawClaimPriority] = Field(default_factory=list)
    notes: list[str] = Field(default_factory=list)


class InvestigationPlanInput(MeridianModel):
    claims: list[Claim] = Field(min_length=1, max_length=100)
    profile: ProfileName = "standard"
    use_template_only: bool = False


class InvestigationPlanOutput(MeridianModel):
    plan: InvestigationPlan
