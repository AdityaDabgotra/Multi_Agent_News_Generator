"""Schemas and tolerance policy for A08 Numeric and Statistical Verifier."""

from __future__ import annotations

from pathlib import Path
from typing import Any, Literal

import yaml
from pydantic import BaseModel, ConfigDict, Field, ValidationError

from meridian.core.errors import PolicyError
from meridian.schemas import Claim, Evidence, MeridianModel

ToleranceClass = Literal["exact", "rounded", "approximate"]
ComparisonType = Literal["change", "ratio", "rank", "threshold"]
NumericOutcome = Literal["match", "mismatch", "unit_issue", "denominator_issue", "unverifiable"]


class ToleranceBand(MeridianModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    rel_tol: float = Field(ge=0.0, le=1.0)
    abs_tol: float = Field(ge=0.0)


class TolerancePolicy(MeridianModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    version: str = "1.0"
    exact: ToleranceBand = Field(default_factory=lambda: ToleranceBand(rel_tol=0.0, abs_tol=0.0))
    rounded: ToleranceBand = Field(
        default_factory=lambda: ToleranceBand(rel_tol=0.005, abs_tol=0.5)
    )
    approximate: ToleranceBand = Field(
        default_factory=lambda: ToleranceBand(rel_tol=0.05, abs_tol=1.0)
    )
    percent_vs_percentage_points_strict: bool = True

    def band_for(self, tolerance_class: ToleranceClass) -> ToleranceBand:
        return getattr(self, tolerance_class)  # type: ignore[no-any-return]


def default_tolerance_policy() -> TolerancePolicy:
    """In-code default tolerance policy (kept in sync with config/tolerance_policy.yaml)."""
    return TolerancePolicy()


def load_tolerance_policy(path: str | Path) -> TolerancePolicy:
    """Load and validate tolerance_policy.yaml. Raises PolicyError on any problem."""
    file = Path(path)
    try:
        raw: Any = yaml.safe_load(file.read_text(encoding="utf-8"))
    except FileNotFoundError as exc:
        raise PolicyError(f"tolerance policy file not found: {file}") from exc
    except yaml.YAMLError as exc:
        raise PolicyError(f"tolerance policy file is not valid YAML: {file}") from exc
    if not isinstance(raw, dict):
        raise PolicyError("tolerance policy file must contain a mapping at the top level")
    try:
        return TolerancePolicy.model_validate(raw)
    except ValidationError as exc:
        raise PolicyError(f"invalid tolerance policy: {exc}") from exc


class RequiredDatum(MeridianModel):
    measure: str = Field(min_length=1, max_length=120)
    source_hint: str = Field(default="", max_length=200)
    period: str = Field(default="", max_length=120)


class ComparisonBaseline(MeridianModel):
    value: float
    period: str = Field(default="", max_length=120)


class ComparisonSpec(MeridianModel):
    type: ComparisonType
    baseline: ComparisonBaseline | None = None


class RawNumericSpec(BaseModel):
    """LLM-facing schema for numeric_spec@1."""

    model_config = ConfigDict(extra="ignore")

    quantity: str = ""
    value: float | None = None
    unit: str = ""
    period_from: str | None = None
    period_to: str | None = None
    geography: str | None = None
    comparison_type: ComparisonType | None = None
    baseline_value: float | None = None
    baseline_period: str | None = None
    required_data: list[RequiredDatum] = Field(default_factory=list)
    formula: str = ""
    tolerance_class: ToleranceClass = "rounded"


class NumericSpec(MeridianModel):
    quantity: str = Field(min_length=1, max_length=200)
    value: float
    unit: str = Field(default="", max_length=80)
    period_from: str | None = Field(default=None, max_length=80)
    period_to: str | None = Field(default=None, max_length=80)
    geography: str | None = Field(default=None, max_length=120)
    comparison: ComparisonSpec | None = None
    required_data: list[RequiredDatum] = Field(default_factory=list, max_length=10)
    formula: str = Field(min_length=1, max_length=300)
    tolerance_class: ToleranceClass = "rounded"


class NumericCheckInput(MeridianModel):
    claim: Claim
    evidence: list[Evidence] = Field(default_factory=list)
    values: dict[str, float] = Field(default_factory=dict)
    spec: NumericSpec | None = None
    tolerance_policy: TolerancePolicy | None = None
    deterministic_only: bool = False


class NumericCheckResult(MeridianModel):
    outcome: NumericOutcome
    claimed_value: float | None = None
    computed_value: float | None = None
    unit: str = ""
    tolerance_class: ToleranceClass = "rounded"
    unit_issue: bool = False
    denominator_issue: bool = False
    spec_source: Literal["caller", "llm", "deterministic"] = "deterministic"
    notes: list[str] = Field(default_factory=list)


class NumericCheckOutput(MeridianModel):
    result: NumericCheckResult
