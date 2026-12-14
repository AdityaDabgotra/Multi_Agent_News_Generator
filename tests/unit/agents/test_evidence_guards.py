# ruff: noqa: E501
"""Deterministic stance guards for A05 (pure)."""

from datetime import date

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


# --- Step 5.5c: facts checklist and day/month names -----------------------------------------------

from meridian.agents.a05_evidence_analyst import FactCheck, stance_from_facts, ungrounded_day_names  # noqa: E402


def facts(*statuses: str) -> list[FactCheck]:
    return [FactCheck(fact=f"fact {i}", status=s) for i, s in enumerate(statuses)]  # type: ignore[arg-type]


@pytest.mark.parametrize(
    ("statuses", "expected"),
    [
        ((), None),
        (("found",), Stance.SUPPORTS),
        (("found", "found", "found"), Stance.SUPPORTS),
        (("found", "contradicted"), Stance.REFUTES),
        (("absent", "contradicted"), Stance.REFUTES),
        (("contradicted",), Stance.REFUTES),
        (("found", "absent"), Stance.CONTEXT),
        (("absent", "found", "absent"), Stance.CONTEXT),
        (("absent",), Stance.IRRELEVANT),
        (("absent", "absent"), Stance.IRRELEVANT),
    ],
)
def test_the_stance_is_derived_from_the_checklist(
    statuses: tuple[str, ...], expected: Stance | None
) -> None:
    assert stance_from_facts(facts(*statuses)) is expected


def test_a_checklist_with_an_unknown_status_is_not_accepted() -> None:
    with pytest.raises(ValueError):
        FactCheck(fact="x", status="maybe")  # type: ignore[arg-type]


@pytest.mark.parametrize(
    ("claim", "quote", "missing"),
    [
        ("He spoke on Saturday.", "He spoke on Sunday (December 6, 2026).", ["saturday"]),
        ("He spoke on Sunday.", "He spoke on Sunday (December 6, 2026).", []),
        ("It happened in November.", "It happened in december.", ["november"]),
        ("In May the bank met.", "The bank met.", []),  # 'may' and 'march' are ordinary words
        ("On Monday and Tuesday.", "On monday only.", ["tuesday"]),
        ("No names here.", "Sunday", []),
    ],
)
def test_day_and_month_names_of_the_claim_must_be_in_the_quote(
    claim: str, quote: str, missing: list[str]
) -> None:
    assert ungrounded_day_names(claim, quote) == missing


def test_a_wrong_day_cannot_support_even_when_the_model_says_so() -> None:
    result = apply_guards(
        Stance.SUPPORTS,
        claim_text="He said on Saturday that he had won enough support.",
        quote="He said on Sunday (December 6, 2026) that he had won enough support.",
        directness=Directness.DIRECT_SECONDARY,
        source_type=SourceType.SECONDARY,
    )
    assert result.stance is Stance.CONTEXT and "saturday" in result.notes[0]
    assert len(result.notes) == 1  # lowered once, not twice


def test_a_wrong_day_and_a_missing_number_give_one_lowering_note_not_two() -> None:
    result = apply_guards(
        Stance.SUPPORTS,
        claim_text="On Saturday the bank raised rates by 25 basis points.",
        quote="On Sunday the bank raised rates.",
        directness=Directness.DIRECT_SECONDARY,
        source_type=SourceType.SECONDARY,
    )
    assert result.stance is Stance.CONTEXT and len(result.notes) == 1


@pytest.mark.parametrize("stance", [Stance.SUPPORTS, Stance.REFUTES])
@pytest.mark.parametrize(
    "quote",
    [
        "Vale and his ministers were sworn in after the vote, bringing the 38th cabinet into office.",
        "Vale was sworn in on Thursday, shortly after winning a confidence vote of 58 to 50.",
        "The \u201cchange\u201d bloc won the confidence vote on Thursday.",
    ],
)
def test_a_later_event_neither_confirms_nor_denies_what_was_said(
    stance: Stance, quote: str
) -> None:
    # SYNTHETIC, modelled on two wrong judgements in a real run (2026-12-12)
    result = apply_guards(
        stance,
        claim_text="Vale told President Oru that he had formed a cabinet.",
        quote=quote,
        directness=Directness.DIRECT_SECONDARY,
        source_type=SourceType.SECONDARY,
    )
    assert result.stance is Stance.CONTEXT


@pytest.mark.parametrize(
    "quote",
    [
        "Vale informed President Oru that he had formed a cabinet.",
        "Mr. President, I have the honor of informing you that I will present the cabinet.",
        "\u201cI have managed to form a cabinet,\u201d the party leader posted.",
        "Vale called Oru to say the cabinet was ready.",
        "Vale never told the president anything of the kind.",
    ],
)
def test_a_quote_that_reports_the_saying_keeps_its_stance(quote: str) -> None:
    result = apply_guards(
        Stance.REFUTES,
        claim_text="Vale told President Oru that he had formed a cabinet.",
        quote=quote,
        directness=Directness.DIRECT_SECONDARY,
        source_type=SourceType.SECONDARY,
    )
    assert result.stance is Stance.REFUTES


def test_claims_that_are_not_about_speech_are_untouched() -> None:
    result = apply_guards(
        Stance.REFUTES,
        claim_text="Vale resigned as premier on Sunday.",
        quote="Vale was removed by a vote on Thursday.",
        directness=Directness.DIRECT_SECONDARY,
        source_type=SourceType.SECONDARY,
    )
    assert result.stance is Stance.REFUTES


@pytest.mark.parametrize(
    ("quote", "expected"),
    [
        ("Vale is preparing to reveal that he has formed a cabinet.", Stance.CONTEXT),
        ("Vale told the president he was ready to form a cabinet.", Stance.CONTEXT),
        ("Within hours Vale will announce that he has formed a cabinet.", Stance.CONTEXT),
        ("Vale has formed a cabinet and is expected to be sworn in.", Stance.SUPPORTS),
        ("Vale said he had formed a cabinet and would seek approval.", Stance.SUPPORTS),
        ("Vale, who plans to retire soon, spoke to reporters.", Stance.SUPPORTS),
    ],
)
def test_a_forecast_does_not_support_that_it_happened(quote: str, expected: Stance) -> None:
    # SYNTHETIC, modelled on a preview counted as support in a real run (2026-12-12)
    result = apply_guards(
        Stance.SUPPORTS,
        claim_text="Vale has formed a new cabinet.",
        quote=quote,
        directness=Directness.DIRECT_SECONDARY,
        source_type=SourceType.SECONDARY,
    )
    assert result.stance is expected


def test_a_claim_about_a_plan_may_be_supported_by_a_plan() -> None:
    result = apply_guards(
        Stance.SUPPORTS,
        claim_text="Vale plans to form a new cabinet.",
        quote="Vale is preparing to form a cabinet.",
        directness=Directness.DIRECT_SECONDARY,
        source_type=SourceType.SECONDARY,
    )
    assert result.stance is Stance.SUPPORTS


def test_a_word_that_merely_starts_alike_does_not_hide_a_forecast() -> None:
    # SYNTHETIC: "Former" once passed for "formed"
    result = apply_guards(
        Stance.SUPPORTS,
        claim_text="Vale has formed a new government.",
        quote="Former army chief Vale announced that he is ready to form a new government",
        directness=Directness.DIRECT_SECONDARY,
        source_type=SourceType.SECONDARY,
    )
    assert result.stance is Stance.CONTEXT


@pytest.mark.parametrize(
    ("claim", "quote", "expected"),
    [
        (
            "Vale took office in July 2022.",
            "Vale won the election and held office on 25 July 2022.",
            Stance.CONTEXT,
        ),
        (
            "Vale took office in July 2022.",
            "Vale did not take office in July 2022.",
            Stance.REFUTES,
        ),
        ("Vale took office in July 2022.", "Vale took office in August 2022.", Stance.REFUTES),
        ("Vale took office in July 2022.", "Vale took office much later.", Stance.REFUTES),
        (
            "Vale cut the rate to 9 percent in July 2022.",
            "Vale cut the rate to 5 percent in July 2022.",
            Stance.REFUTES,
        ),
    ],
)
def test_a_quote_with_the_claims_own_date_does_not_refute_it(
    claim: str, quote: str, expected: Stance
) -> None:
    # SYNTHETIC, modelled on an agreeing quote judged "refutes" in the 2026-12-13 evaluation
    result = apply_guards(
        Stance.REFUTES,
        claim_text=claim,
        quote=quote,
        directness=Directness.DIRECT_SECONDARY,
        source_type=SourceType.SECONDARY,
    )
    assert result.stance is expected


def guarded(claim: str, quote: str, published_on: date | None = None) -> Stance:
    return apply_guards(
        Stance.SUPPORTS,
        claim_text=claim,
        quote=quote,
        directness=Directness.DIRECT_SECONDARY,
        source_type=SourceType.SECONDARY,
        published_on=published_on,
    ).stance


@pytest.mark.parametrize(
    ("quote", "published_on", "expected"),
    [
        ("Vale said he had formed a cabinet.", date(2026, 12, 6), Stance.SUPPORTS),  # a Sunday
        ("Vale said he had formed a cabinet.", date(2026, 12, 8), Stance.SUPPORTS),  # 2 days on
        ("Vale said he had formed a cabinet.", date(2026, 12, 9), Stance.CONTEXT),
        ("Vale said he had formed a cabinet.", date(2026, 12, 5), Stance.CONTEXT),  # before
        ("Vale said he had formed a cabinet.", None, Stance.CONTEXT),
        ("Vale said on Thursday he had formed a cabinet.", date(2026, 12, 6), Stance.CONTEXT),
    ],
)
def test_a_page_published_that_weekday_need_not_name_it(
    quote: str, published_on: date | None, expected: Stance
) -> None:
    claim = "Vale said on Sunday that he had formed a cabinet."
    assert guarded(claim, quote, published_on) is expected


@pytest.mark.parametrize(
    ("claim", "quote", "expected"),
    [
        ("Probe-3 landed on the moon.", "The lander landed on the moon.", Stance.SUPPORTS),
        ("Probe-3 landed on the moon.", "Probe-2 landed on the moon.", Stance.CONTEXT),
        ("Probe-3 carried 3 rovers.", "The lander carried rovers.", Stance.CONTEXT),
        ("The probe carried 3 rovers.", "The probe carried rovers.", Stance.CONTEXT),
    ],
)
def test_a_number_inside_a_name_need_not_be_repeated(
    claim: str, quote: str, expected: Stance
) -> None:
    assert guarded(claim, quote) is expected


@pytest.mark.parametrize(
    ("claim", "quote", "page_text", "expected"),
    [
        ("Vale said on Saturday the talks ended.", "Vale said the talks ended.",
         "He spoke on Saturday.", Stance.SUPPORTS),
        ("Vale said on Saturday the talks ended.", "Vale said on Monday the talks ended.",
         "He spoke on Saturday.", Stance.CONTEXT),
        ("Vale said on Saturday the talks ended.", "Vale said the talks ended.",
         "No day is given.", Stance.CONTEXT),
        ("Vale said in June the talks ended.", "Vale said the talks ended.",
         "It was June.", Stance.CONTEXT),
    ],
)  # fmt: skip
def test_the_page_may_supply_the_weekday_but_not_the_month(
    claim: str, quote: str, page_text: str, expected: Stance
) -> None:
    result = apply_guards(
        Stance.SUPPORTS,
        claim_text=claim,
        quote=quote,
        directness=Directness.DIRECT_SECONDARY,
        source_type=SourceType.SECONDARY,
        page_text=page_text,
    )
    assert result.stance is expected
