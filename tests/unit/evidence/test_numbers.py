"""Number grounding: a claim may not contain a figure that its quoted source does not contain."""

import pytest
from hypothesis import given
from hypothesis import strategies as st

from meridian.evidence import extract_numbers, strip_dates, ungrounded_numbers

SOURCE = (
    "The Northern Reserve Bank raised its benchmark interest rate by 25 basis points on Tuesday, "
    "according to a statement from its monetary policy committee."
)


def test_real_defect_25_basis_points_became_2_5_percentage_points() -> None:
    """Observed with qwen3:4b on 2026-12-02: the quote was right, the claim's number was not."""
    bad = "The Northern Reserve Bank raised its benchmark interest rate by 2.5 percentage points."
    assert ungrounded_numbers(bad, SOURCE) == ["2.5"]


def test_faithful_claim_has_no_ungrounded_numbers() -> None:
    good = "The Northern Reserve Bank raised its benchmark interest rate by 25 basis points."
    assert ungrounded_numbers(good, SOURCE) == []


def test_a_wrong_number_that_exists_elsewhere_in_the_quote_is_still_a_match() -> None:
    # Documented limit: grounding checks presence, not which figure a phrase refers to.
    assert ungrounded_numbers("Inflation was 25 percent", "Inflation was 4.1, rates rose 25") == []


@pytest.mark.parametrize(
    ("claim", "source"),
    [
        ("Turnout was 1000 people", "Turnout was 1,000 people"),
        ("Turnout was 1,000 people", "Turnout was 1000 people"),
        ("Inflation was 4.10 percent", "Inflation was 4.1 percent"),
        ("Inflation was 4.1%", "inflation reached 4.1 percent"),
        ("It rose 25.", "It rose 25"),
        ("The vote was 3 to 2", "The vote was three to two"),  # source words ground digits
    ],
)
def test_equal_numbers_in_different_notation_are_grounded(claim: str, source: str) -> None:
    assert ungrounded_numbers(claim, source) == []


@pytest.mark.parametrize(
    ("claim", "source", "expected"),
    [
        ("Rates rose 25 points", "Rates rose 2.5 points", ["25"]),
        ("Rates rose 2.5 points", "Rates rose 25 points", ["2.5"]),
        ("Rates rose 250 points", "Rates rose 25 points", ["250"]),
        ("Turnout was 1,000", "Turnout was 10,000", ["1000"]),
        ("It rose 3 and then 7", "It rose 3", ["7"]),
        ("It rose 7 and 7 and 7", "It rose 3", ["7"]),  # reported once
    ],
)
def test_different_numbers_are_ungrounded(claim: str, source: str, expected: list[str]) -> None:
    assert ungrounded_numbers(claim, source) == expected


def test_number_words_in_the_claim_are_not_checked() -> None:
    assert ungrounded_numbers("Seven members voted", "Members voted") == []
    assert ungrounded_numbers("No one voted", "Nobody voted") == []


@pytest.mark.parametrize(
    "claim",
    [
        "The bank raised rates on 10 November 2026.",
        "The bank raised rates on November 10, 2026.",
        "The bank raised rates on 10th of November.",
        "The bank raised rates on 2026-11-10.",
        "Inflation reached 4.1 percent in October 2026.",
        "Inflation reached 4.1 percent in 2024.",
        "The bank raised rates on 10 Nov. 2026.",
    ],
)
def test_dates_introduced_by_date_conversion_are_not_required_in_the_source(claim: str) -> None:
    source = "Inflation reached 4.1 percent. The bank raised rates on Tuesday."
    assert ungrounded_numbers(claim, source) == []


def test_dates_do_not_hide_real_figures_next_to_them() -> None:
    claim = "On 10 November 2026 the bank raised rates by 50 basis points."
    assert ungrounded_numbers(claim, "The bank raised rates by 25 basis points.") == ["50"]


def test_strip_dates_removes_dates_but_keeps_other_numbers() -> None:
    stripped = strip_dates("Rates rose 25 points on 10 November 2026 and 2026-11-11.")
    assert "25" in stripped and "2026" not in stripped and "November" not in stripped


def test_digits_inside_identifiers_are_not_numbers() -> None:
    assert extract_numbers("COVID19 and A1 and Q3") == []
    assert extract_numbers("3rd place, 1st round") == ["3", "1"]


def test_extract_numbers_order_and_dedupe() -> None:
    assert extract_numbers("7, then 3, then 7 and 3.50 and 3.5") == ["7", "3", "3.5"]


def test_empty_and_numberless_inputs() -> None:
    assert ungrounded_numbers("", "") == []
    assert ungrounded_numbers("No figures here", "") == []
    assert ungrounded_numbers("It rose 5", "") == ["5"]


_NUMERIC_TEXT = st.text(alphabet="0123456789 .,-%$", max_size=60)


@given(_NUMERIC_TEXT)
def test_a_text_never_has_ungrounded_numbers_against_itself(text: str) -> None:
    assert ungrounded_numbers(text, text) == []


@given(_NUMERIC_TEXT, _NUMERIC_TEXT)
def test_result_is_unique_and_only_contains_claim_numbers(claim: str, source: str) -> None:
    result = ungrounded_numbers(claim, source)
    assert len(result) == len(set(result))
    assert set(result) <= set(extract_numbers(strip_dates(claim)))
