# ruff: noqa: E501
"""Deterministic stance guards for A05 (pure)."""

import pytest

from meridian.agents.a05_evidence_analyst import apply_guards, cap_directness, hedge_markers
from meridian.schemas import Directness, SourceType, Stance

CLAIM = "The central bank raised its benchmark rate by 25 basis points."


def guard(
    stance: Stance,
    quote: str,
    directness: Directness = Directness.DIRECT_SECONDARY,
    source: SourceType = SourceType.SECONDARY,
):
    return apply_guards(
        stance, claim_text=CLAIM, quote=quote, directness=directness, source_type=source
    )


def test_a_plain_statement_with_the_same_number_keeps_its_support() -> None:
    result = guard(
        Stance.SUPPORTS, "The central bank raised its benchmark rate by 25 basis points on Tuesday."
    )
    assert result.stance is Stance.SUPPORTS and result.notes == ()


@pytest.mark.parametrize(
    "quote",
    [
        "The bank could raise its benchmark rate by 25 basis points.",
        "If confirmed, the bank raised its benchmark rate by 25 basis points.",
        "The bank may raise its benchmark rate by 25 basis points.",
        "The bank allegedly raised its benchmark rate by 25 basis points.",
        "Unconfirmed reports say the bank raised rates by 25 basis points.",
        "Rumours say the bank raised rates by 25 basis points.",
        "The bank might raise rates by 25 basis points.",
        "The bank reportedly raised rates by 25 basis points.",
    ],
)
def test_hedged_support_is_only_context(quote: str) -> None:
    result = guard(Stance.SUPPORTS, quote)
    assert result.stance is Stance.CONTEXT and any("hedged" in n for n in result.notes)


def test_may_the_month_is_not_a_hedge() -> None:
    result = guard(
        Stance.SUPPORTS, "In May the central bank raised its benchmark rate by 25 basis points."
    )
    assert result.stance is Stance.SUPPORTS


def test_a_denial_is_not_weakened_by_could_not_or_may_not() -> None:
    quote = "The bank could not have raised its benchmark rate by 25 basis points; it may not meet until May."
    assert guard(Stance.REFUTES, quote).stance is Stance.REFUTES


def test_an_alleged_refutation_is_only_context() -> None:
    assert (
        guard(Stance.REFUTES, "An unconfirmed post says the bank held rates.").stance
        is Stance.CONTEXT
    )


def test_support_needs_the_claims_numbers_in_the_quote() -> None:
    result = guard(Stance.SUPPORTS, "The central bank raised its benchmark rate on Tuesday.")
    assert result.stance is Stance.CONTEXT and "25" in result.notes[0]
    different = guard(
        Stance.SUPPORTS, "The central bank raised its benchmark rate by 50 basis points."
    )
    assert different.stance is Stance.CONTEXT


def test_a_refutation_with_a_different_number_is_still_a_refutation() -> None:
    result = guard(Stance.REFUTES, "The central bank raised its benchmark rate by 50 basis points.")
    assert result.stance is Stance.REFUTES


def test_context_and_irrelevant_are_never_strengthened() -> None:
    for stance in (Stance.CONTEXT, Stance.IRRELEVANT):
        assert (
            guard(stance, "The central bank raised its benchmark rate by 25 basis points.").stance
            is stance
        )


@pytest.mark.parametrize(
    ("source", "expected"),
    [
        (SourceType.PRIMARY_OFFICIAL, Directness.PRIMARY),
        (SourceType.PRIMARY_ORIGINAL_REPORTING, Directness.PRIMARY),
        (SourceType.ACADEMIC, Directness.PRIMARY),
        (SourceType.SECONDARY, Directness.DIRECT_SECONDARY),
        (SourceType.AGGREGATOR, Directness.DIRECT_SECONDARY),
        (SourceType.SOCIAL, Directness.DIRECT_SECONDARY),
        (SourceType.FACT_CHECK, Directness.DIRECT_SECONDARY),
    ],
)
def test_only_primary_source_types_can_be_primary(source: SourceType, expected: Directness) -> None:
    assert cap_directness(Directness.PRIMARY, source) is expected
    assert cap_directness(Directness.INDIRECT, source) is Directness.INDIRECT  # never raised


def test_guards_never_strengthen_a_stance() -> None:
    order = {Stance.IRRELEVANT: 0, Stance.CONTEXT: 1, Stance.SUPPORTS: 2, Stance.REFUTES: 2}
    for stance in Stance:
        for quote in ("The bank could raise it by 25 basis points.", "Rates rose 25 basis points."):
            assert order[guard(stance, quote).stance] <= order[stance]


def test_hedge_markers_lists_each_marker_once() -> None:
    assert hedge_markers("It could, if confirmed, be so; it could.", Stance.SUPPORTS) == [
        "could",
        "if",
    ]
    assert hedge_markers("anything allegedly", Stance.CONTEXT) == []
