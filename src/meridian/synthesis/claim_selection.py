"""Which extracted claims are worth researching (pure, deterministic, no model).

Research is the expensive step (search credits, minutes of model time per claim), so only a few
claims of an article are taken: verifiable ones, most check-worthy first, then higher impact, then
earlier in the article. ``check_worthiness`` is the extractor model's own score and is not
calibrated; it only orders the queue and never changes a verdict.
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass
from typing import Literal

from meridian.schemas import Claim, Impact

SkipReason = Literal["not_verifiable", "low_check_worthiness", "over_limit"]
_IMPACT_RANK = {Impact.HIGH: 2, Impact.MEDIUM: 1, Impact.LOW: 0}


@dataclass(frozen=True, slots=True)
class SkippedClaim:
    claim: Claim
    reason: SkipReason


@dataclass(frozen=True, slots=True)
class ClaimSelection:
    selected: tuple[Claim, ...]
    skipped: tuple[SkippedClaim, ...]


def select_claims(
    claims: Sequence[Claim], max_claims: int, *, min_check_worthiness: float = 0.0
) -> ClaimSelection:
    """At most ``max_claims`` claims in research order, and why each other one was left out."""
    if max_claims < 1:
        raise ValueError("max_claims must be at least 1")
    ranked = sorted(
        claims,
        key=lambda c: (-c.check_worthiness, -_IMPACT_RANK[c.impact], c.original_span[0]),
    )
    selected: list[Claim] = []
    skipped: list[SkippedClaim] = []
    for claim in ranked:
        if not claim.verifiable:
            skipped.append(SkippedClaim(claim, "not_verifiable"))
        elif claim.check_worthiness < min_check_worthiness:
            skipped.append(SkippedClaim(claim, "low_check_worthiness"))
        elif len(selected) >= max_claims:
            skipped.append(SkippedClaim(claim, "over_limit"))
        else:
            selected.append(claim)
    return ClaimSelection(tuple(selected), tuple(skipped))
