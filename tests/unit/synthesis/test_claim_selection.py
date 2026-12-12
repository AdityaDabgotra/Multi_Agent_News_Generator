"""Claim selection: which claims get the expensive research step. SYNTHETIC claims."""

import pytest

from meridian.core import uuid7
from meridian.schemas import Claim, ClaimType, Impact
from meridian.synthesis import select_claims


def claim(
    name: str, worth: float, start: int = 0, impact: Impact = Impact.LOW, verifiable: bool = True
) -> Claim:
    return Claim(
        claim_id=uuid7(),
        article_id=uuid7(),
        text=f"Synthetic claim number {name}.",
        original_span=(start, start + 5),
        claim_type=ClaimType.EVENT,
        check_worthiness=worth,
        verifiable=verifiable,
        non_verifiable_reason=None if verifiable else "opinion",
        impact=impact,
    )


def names(claims: tuple[Claim, ...]) -> list[str]:
    return [c.text.split()[-1].rstrip(".") for c in claims]


def test_order_is_worthiness_then_impact_then_position() -> None:
    claims = [
        claim("late", 0.5, start=90),
        claim("early", 0.5, start=10),
        claim("grave", 0.5, start=99, impact=Impact.HIGH),
        claim("top", 0.9, start=200),
    ]
    assert names(select_claims(claims, 4).selected) == ["top", "grave", "early", "late"]


def test_every_claim_left_out_has_a_reason() -> None:
    claims = [
        claim("opinion", 1.0, verifiable=False),
        claim("first", 0.9),
        claim("second", 0.8),
        claim("weak", 0.1),
    ]
    picked = select_claims(claims, 1, min_check_worthiness=0.3)
    assert names(picked.selected) == ["first"]
    assert [s.reason for s in picked.skipped] == [
        "not_verifiable",
        "over_limit",
        "low_check_worthiness",
    ]


def test_the_limit_must_be_positive() -> None:
    with pytest.raises(ValueError):
        select_claims([], 0)
