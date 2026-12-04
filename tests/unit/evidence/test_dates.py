"""Date consistency: dates a model wrote must exist and agree with an adjacent weekday."""

import pytest
from hypothesis import given
from hypothesis import strategies as st

from meridian.evidence import date_problems


def test_real_defect_tuesday_written_next_to_a_wednesday_date() -> None:
    """Observed with prompt v2 on 2026-12-02: 'Tuesday, 2026-12-02' (2026-12-02 is a Wednesday)."""
    problems = date_problems("The bank raised its rate by 25 basis points on Tuesday, 2026-12-02.")
    assert len(problems) == 1
    assert "Tuesday" in problems[0] and "Wednesday" in problems[0] and "2026-12-02" in problems[0]


@pytest.mark.parametrize(
    "text",
    [
        "on Wednesday, 2026-12-02 the bank acted",
        "on Wednesday 2 December 2026 the bank acted",
        "on 2 December 2026 (Wednesday) the bank acted",
        "on December 2, 2026 (Wed) the bank acted",
        "on Wed. 2nd of December 2026 the bank acted",
        "on 2026-12-02, Wednesday, the bank acted",
    ],
)
def test_matching_weekday_and_date_is_fine(text: str) -> None:
    assert date_problems(text) == []


@pytest.mark.parametrize(
    "text",
    [
        "on Tuesday 2 December 2026 the bank acted",
        "on 2 December 2026 (Tuesday) the bank acted",
        "on Tuesday, December 2, 2026 the bank acted",
        "on Tues. 2026-12-02 the bank acted",
        "on 2026-12-02 (Fri) the bank acted",
    ],
)
def test_wrong_weekday_is_reported_in_every_supported_form(text: str) -> None:
    assert len(date_problems(text)) == 1


@pytest.mark.parametrize(
    "text",
    [
        "on 2026-02-30 it rose",
        "on 30 February 2026 it rose",
        "on April 31, 2026 it rose",
        "2026-13-01",
    ],
)
def test_dates_that_do_not_exist_are_reported(text: str) -> None:
    (problem,) = date_problems(text)
    assert "not a real calendar date" in problem


def test_leap_day_is_real_only_in_leap_years() -> None:
    assert date_problems("on 2028-02-29 it rose") == []
    assert len(date_problems("on 2026-02-29 it rose")) == 1


@pytest.mark.parametrize(
    "text",
    [
        "It rose on Tuesday.",  # no complete date
        "It rose in October 2026.",  # no day
        "It rose on 2 December.",  # no year
        "It rose in 2026.",
        "Tuesday 2 Wednesday 2026",  # not a month name
        "Friday's inflation figure was 4.1 percent in October 2026",  # weekday not adjacent
        "",
    ],
)
def test_things_that_are_not_checkable_are_not_reported(text: str) -> None:
    assert date_problems(text) == []


def test_the_sources_own_inconsistency_is_not_held_against_a_faithful_claim() -> None:
    source = "The vote took place on Tuesday, 2026-12-02, officials said."
    assert date_problems("The vote took place on Tuesday, 2026-12-02.", source) == []
    assert date_problems("The vote took place on Tuesday, 2026-12-02.", "No dates here") != []


def test_a_claim_cannot_borrow_the_source_for_a_different_pairing() -> None:
    source = "The vote took place on Tuesday, 2026-12-01."
    assert date_problems("The vote took place on Tuesday, 2026-12-02.", source) != []


def test_each_wrong_date_is_reported_once() -> None:
    text = "From Monday 2026-12-02 to Friday 2026-12-03."
    assert len(date_problems(text)) == 2


@given(st.text(max_size=200))
def test_never_raises_on_arbitrary_text(text: str) -> None:
    assert isinstance(date_problems(text, text[::-1]), list)
