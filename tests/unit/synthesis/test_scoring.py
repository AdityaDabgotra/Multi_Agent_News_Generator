"""Scoring verdicts against known answers."""

import pytest

from meridian.schemas import Label
from meridian.synthesis.scoring import score, summarise


@pytest.mark.parametrize(
    ("expected", "label", "outcome"),
    [
        ("true", Label.STRONGLY_SUPPORTED, "correct"),
        ("true", Label.INSUFFICIENT_EVIDENCE, "abstained"),
        ("true", Label.MIXED_EVIDENCE, "wrong"),
        ("true", Label.CONTRADICTED, "opposite"),
        ("false", Label.SUPPORTED, "opposite"),
        ("false", Label.CONTRADICTED, "correct"),
        ("outdated", Label.OUTDATED_OR_MISLEADING_CONTEXT, "correct"),
        ("outdated", Label.STRONGLY_SUPPORTED, "opposite"),
        ("unknown", Label.UNVERIFIED, "correct"),
        ("unknown", Label.CONTRADICTED, "opposite"),
    ],
)
def test_each_answer_is_scored(expected: str, label: Label, outcome: str) -> None:
    assert score(expected, label) == outcome


def test_summary_counts_by_outcome_and_kind() -> None:
    s = summarise(
        [("true", Label.SUPPORTED), ("true", Label.UNVERIFIED), ("false", Label.SUPPORTED)]
    )
    assert s.counts == {"correct": 1, "abstained": 1, "wrong": 0, "opposite": 1}
    assert s.by_expected == {"false": (0, 1), "true": (1, 2)}


def test_an_unknown_kind_of_answer_is_refused() -> None:
    with pytest.raises(ValueError):
        score("maybe", Label.SUPPORTED)
