"""A19 Claim Grouper (quarantined)."""

from pathlib import Path

from meridian.agents.a19_claim_grouper.agent import ClaimGrouperAgent, may_merge
from meridian.agents.a19_claim_grouper.schemas import GroupInput, GroupOutput, RawClaimGroups

PROMPTS_DIR = Path(__file__).parent / "prompts"

__all__ = [
    "PROMPTS_DIR",
    "ClaimGrouperAgent",
    "GroupInput",
    "GroupOutput",
    "RawClaimGroups",
    "may_merge",
]
