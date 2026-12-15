"""Impact assessment policy (blueprint sections 12.1 and 16).

Evaluates claim impact from claim type, topic stems, named private individuals, and audience reach,
loaded from ``config/impact_policy.yaml`` or the in-code defaults (kept in sync by tests).
"""

from __future__ import annotations

from pathlib import Path
from typing import Any, Literal

import yaml
from pydantic import ConfigDict, ValidationError, field_validator

from meridian.core.errors import PolicyError
from meridian.schemas import ClaimType, Impact, MeridianModel

AudienceReach = Literal["local", "national", "global"]

_DEFAULT_HIGH_STEMS: tuple[str, ...] = (
    "election", "vote", "ballot", "vaccin", "outbreak", "pandemic", "died", "death", "killed",
    "casualt", "evacuat", "arrest", "charged", "convicted", "indicted", "terror", "bankrupt",
    "default", "recall",
)  # fmt: skip

_DEFAULT_MEDIUM_TYPES: frozenset[ClaimType] = frozenset(
    {
        ClaimType.STATISTIC,
        ClaimType.CAUSAL,
        ClaimType.QUOTE,
        ClaimType.ATTRIBUTION,
    }
)


class ImpactPolicy(MeridianModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    version: str = "1.0"
    high_impact_stems: tuple[str, ...] = _DEFAULT_HIGH_STEMS
    medium_claim_types: frozenset[ClaimType] = _DEFAULT_MEDIUM_TYPES
    private_person_is_high: bool = True
    global_reach_elevates_low_to_medium: bool = True

    @field_validator("high_impact_stems")
    @classmethod
    def _clean_stems(cls, stems: tuple[str, ...]) -> tuple[str, ...]:
        cleaned = tuple(s.strip().lower() for s in stems)
        if any(not s for s in cleaned):
            raise ValueError("high_impact_stems must not contain empty strings")
        return cleaned


def default_impact_policy() -> ImpactPolicy:
    """In-code default impact policy (kept in sync with config/impact_policy.yaml)."""
    return ImpactPolicy()


def load_impact_policy(path: str | Path) -> ImpactPolicy:
    """Load and validate an impact policy YAML file. Raises PolicyError on any problem."""
    file = Path(path)
    try:
        raw: Any = yaml.safe_load(file.read_text(encoding="utf-8"))
    except FileNotFoundError as exc:
        raise PolicyError(f"impact policy file not found: {file}") from exc
    except yaml.YAMLError as exc:
        raise PolicyError(f"impact policy file is not valid YAML: {file}") from exc
    if not isinstance(raw, dict):
        raise PolicyError("impact policy file must contain a mapping at the top level")
    try:
        return ImpactPolicy.model_validate(raw)
    except ValidationError as exc:
        raise PolicyError(f"invalid impact policy: {exc}") from exc


def assess_impact(
    claim_type: ClaimType,
    text: str,
    *,
    mentions_private_person: bool = False,
    audience_reach: AudienceReach | None = None,
    policy: ImpactPolicy | None = None,
) -> Impact:
    """Determine claim impact under the given (or default) ImpactPolicy."""
    pol = policy or default_impact_policy()
    if pol.private_person_is_high and mentions_private_person:
        return Impact.HIGH
    lowered = text.lower()
    if any(stem in lowered for stem in pol.high_impact_stems):
        return Impact.HIGH
    if claim_type in pol.medium_claim_types:
        return Impact.MEDIUM
    if pol.global_reach_elevates_low_to_medium and audience_reach == "global":
        return Impact.MEDIUM
    return Impact.LOW


def default_impact(claim_type: ClaimType, text: str) -> Impact:
    """Backwards-compatible shortcut using the default impact policy."""
    return assess_impact(claim_type, text)
