"""PLACEHOLDER impact heuristic.

The blueprint defines impact as a function of claim type, topic, named private individuals and
audience reach, configured in ``impact_policy.yaml``. That policy file and the entity data it
needs do not exist yet, so this module provides a deliberately simple, documented stand-in.
Replace it when the real policy is built.
"""

from meridian.schemas import ClaimType, Impact

_HIGH_IMPACT_STEMS = (
    "election", "vote", "ballot", "vaccin", "outbreak", "pandemic", "died", "death", "killed",
    "casualt", "evacuat", "arrest", "charged", "convicted", "indicted", "terror", "bankrupt",
    "default", "recall",
)  # fmt: skip
_MEDIUM_TYPES = {
    ClaimType.STATISTIC,
    ClaimType.CAUSAL,
    ClaimType.QUOTE,
    ClaimType.ATTRIBUTION,
}


def default_impact(claim_type: ClaimType, text: str) -> Impact:
    lowered = text.lower()
    if any(stem in lowered for stem in _HIGH_IMPACT_STEMS):
        return Impact.HIGH
    if claim_type in _MEDIUM_TYPES:
        return Impact.MEDIUM
    return Impact.LOW
