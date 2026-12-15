from pathlib import Path

import pytest

from meridian.agents.a03_claim_extractor import (
    ImpactPolicy,
    assess_impact,
    default_impact,
    default_impact_policy,
    load_impact_policy,
)
from meridian.core import PolicyError
from meridian.schemas import ClaimType, Impact


def test_config_impact_policy_matches_code_defaults(repo_root: Path) -> None:
    loaded = load_impact_policy(repo_root / "config" / "impact_policy.yaml")
    assert loaded == default_impact_policy()


def test_assess_impact_levels() -> None:
    assert default_impact(ClaimType.EVENT, "Voters went to the ballot box.") is Impact.HIGH
    assert default_impact(ClaimType.STATISTIC, "GDP rose 2% last quarter.") is Impact.MEDIUM
    assert default_impact(ClaimType.EVENT, "The bridge opened on Monday.") is Impact.LOW
    assert (
        assess_impact(ClaimType.EVENT, "Jane Doe moved to Lisbon.", mentions_private_person=True)
        is Impact.HIGH
    )
    assert (
        assess_impact(ClaimType.EVENT, "The bridge opened on Monday.", audience_reach="global")
        is Impact.MEDIUM
    )


def test_load_impact_policy_rejects_bad_files(tmp_path: Path) -> None:
    with pytest.raises(PolicyError):
        load_impact_policy(tmp_path / "missing.yaml")

    bad_yaml = tmp_path / "bad.yaml"
    bad_yaml.write_text("high_impact_stems: [", encoding="utf-8")
    with pytest.raises(PolicyError):
        load_impact_policy(bad_yaml)

    unknown = tmp_path / "unknown.yaml"
    unknown.write_text("extra_key: true\n", encoding="utf-8")
    with pytest.raises(PolicyError):
        load_impact_policy(unknown)

    empty_stem = tmp_path / "empty.yaml"
    empty_stem.write_text("high_impact_stems:\n  - ''\n", encoding="utf-8")
    with pytest.raises(PolicyError):
        load_impact_policy(empty_stem)

    custom = ImpactPolicy(high_impact_stems=("customword",))
    assert assess_impact(ClaimType.EVENT, "Contains CustomWord here.", policy=custom) is Impact.HIGH
