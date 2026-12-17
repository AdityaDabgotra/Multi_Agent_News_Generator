"""Schemas for A19 Claim Grouper."""

from __future__ import annotations

from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field

from meridian.schemas import Claim, MeridianModel


class RawClaimGroups(BaseModel):
    """LLM-facing schema for group_claims: claim numbers."""

    model_config = ConfigDict(extra="ignore")

    groups: list[list[int]] = Field(default_factory=list)
    off_topic: list[int] = Field(default_factory=list)


class GroupInput(MeridianModel):
    claims: list[Claim] = Field(min_length=1, max_length=40)
    topic: str = ""


class GroupOutput(MeridianModel):
    merged_into: dict[UUID, UUID] = Field(default_factory=dict)  # dropped claim -> kept claim
    off_topic: list[UUID] = Field(default_factory=list)
