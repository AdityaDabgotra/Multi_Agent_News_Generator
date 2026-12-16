"""Schemas for A13 Neutrality and Framing Auditor."""

from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

from meridian.agents.a12_writer.schemas import LedgerEntry
from meridian.schemas import GeneratedArticle, MeridianModel

IssueKind = Literal[
    "loaded_language",
    "one_sided",
    "false_balance",
    "overclaiming_vs_label",
    "headline_body_mismatch",
    "speculation_as_fact",
]
Severity = Literal["low", "medium", "high"]


class NeutralityIssue(MeridianModel):
    sentence_index: int = Field(ge=-1)  # -1 represents the headline
    kind: IssueKind
    severity: Severity
    message: str = Field(min_length=1, max_length=200)
    suggested_rewrite: str | None = Field(default=None, max_length=400)


class RawNeutralityIssue(BaseModel):
    model_config = ConfigDict(extra="ignore")

    sentence_index: int = 0
    kind: IssueKind = "loaded_language"
    severity: Severity = "medium"
    message: str = ""
    suggested_rewrite: str | None = None


class RawNeutralityReply(BaseModel):
    """LLM-facing schema for neutrality_audit@1."""

    model_config = ConfigDict(extra="ignore")

    issues: list[RawNeutralityIssue] = Field(default_factory=list)


class NeutralityAuditInput(MeridianModel):
    article: GeneratedArticle
    ledger: list[LedgerEntry] = Field(default_factory=list)
    writer_family: str | None = None
    deterministic_only: bool = False


class NeutralityAuditOutput(MeridianModel):
    passed: bool
    issues: list[NeutralityIssue] = Field(default_factory=list)
    high_severity_count: int = 0
    audit_source: Literal["llm+rules", "rules_only"] = "rules_only"
