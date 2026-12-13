"""Scoring automatic verdicts against claims whose answer is known (pure).

A gold claim states a KIND of answer, not an exact label: "true" is satisfied by supported or
strongly supported. An answer of "unverified" or "insufficient evidence" to a claim that does have
an answer is an abstention, which is safer than a wrong label and is counted apart from it.
"""

from __future__ import annotations

from collections import Counter
from collections.abc import Sequence
from dataclasses import dataclass
from typing import Literal

from meridian.schemas import Label

Expected = Literal["true", "false", "outdated", "unknown"]
Outcome = Literal["correct", "abstained", "wrong", "opposite"]

_ACCEPTED: dict[str, frozenset[Label]] = {
    "true": frozenset({Label.SUPPORTED, Label.STRONGLY_SUPPORTED}),
    "false": frozenset({Label.CONTRADICTED}),
    "outdated": frozenset({Label.OUTDATED_OR_MISLEADING_CONTEXT}),
    "unknown": frozenset({Label.UNVERIFIED, Label.INSUFFICIENT_EVIDENCE}),
}
_ABSTAIN = _ACCEPTED["unknown"]
# the worst mistake: saying the reverse of the truth, or upholding old news
_OPPOSITE: dict[str, frozenset[Label]] = {
    "true": _ACCEPTED["false"],
    "false": _ACCEPTED["true"],
    "outdated": _ACCEPTED["true"],
    "unknown": _ACCEPTED["true"] | _ACCEPTED["false"],
}
OUTCOMES: tuple[Outcome, ...] = ("correct", "abstained", "wrong", "opposite")


def score(expected: str, label: Label) -> Outcome:
    if expected not in _ACCEPTED:
        raise ValueError(f"expected must be one of {', '.join(_ACCEPTED)}; got {expected!r}")
    if label in _ACCEPTED[expected]:
        return "correct"
    if label in _OPPOSITE[expected]:
        return "opposite"
    return "abstained" if label in _ABSTAIN else "wrong"


@dataclass(frozen=True, slots=True)
class Summary:
    total: int
    counts: dict[Outcome, int]
    by_expected: dict[str, tuple[int, int]]  # expected -> (correct, total)


def summarise(pairs: Sequence[tuple[str, Label]]) -> Summary:
    """``pairs`` are (expected, label)."""
    outcomes = [(expected, score(expected, label)) for expected, label in pairs]
    counts = Counter(o for _, o in outcomes)
    totals = Counter(e for e, _ in outcomes)
    right = Counter(e for e, o in outcomes if o == "correct")
    return Summary(
        total=len(pairs),
        counts={o: counts[o] for o in OUTCOMES},
        by_expected={e: (right[e], n) for e, n in sorted(totals.items())},
    )
