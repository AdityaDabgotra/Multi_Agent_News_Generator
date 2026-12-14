"""Old reporting presented as current. SYNTHETIC claims; 2026-12-12 is a Saturday."""

from datetime import date

import pytest

from meridian.evidence.temporal import temporal_flags, time_reference
from meridian.schemas import TemporalFlag

SAT = date(2026, 12, 12)


@pytest.mark.parametrize(
    ("claim", "day"),
    [
        ("Vale resigned today.", date(2026, 12, 12)),
        ("Vale resigned yesterday.", date(2026, 12, 11)),
        ("Vale resigned on Sunday.", date(2026, 12, 6)),
        ("Vale resigned on Saturday.", date(2026, 12, 12)),
        ("Vale resigned last week.", date(2026, 12, 5)),
        ("Vale resigned on 3 March 2025.", date(2025, 3, 3)),
    ],
)
def test_the_day_a_claim_points_at(claim: str, day: date) -> None:
    reference = time_reference(claim, SAT)
    assert reference is not None and reference.day == day


@pytest.mark.parametrize(
    "claim",
    ["Vale has formed a cabinet.", "Vale will resign on Sunday.", "Vale plans to resign today."],
)
def test_claims_without_a_past_time_are_not_judged(claim: str) -> None:
    assert time_reference(claim, SAT) is None


@pytest.mark.parametrize(
    ("claim", "dates", "flags"),
    [
        ("Vale resigned today.", [date(2025, 1, 4)], {TemporalFlag.OLD_AS_NEW}),
        ("Vale resigned today.", [date(2025, 1, 4), date(2026, 12, 12)], set()),
        ("Vale resigned today.", [date(2026, 12, 11)], set()),
        ("Vale resigned today.", [date(2025, 1, 4), None], set()),
        ("Vale resigned today.", [], set()),
        ("Vale resigned on 6 December 2026.", [date(2026, 11, 1)], {TemporalFlag.PERIOD_MISMATCH}),
        ("Vale resigned on 6 December 2026.", [date(2026, 12, 8)], set()),
    ],
)
def test_only_support_that_is_all_older_is_flagged(
    claim: str, dates: list[date | None], flags: set[TemporalFlag]
) -> None:
    assert temporal_flags(time_reference(claim, SAT), dates) == flags


@pytest.mark.parametrize(
    ("claim", "day"),
    [
        ("Vale said on Sunday the pact will cut tariffs.", date(2026, 12, 6)),
        ("Vale said the parliament will vote on Sunday.", None),
        ("On Sunday the pact will be signed.", None),
    ],
)
def test_a_saying_in_the_past_about_the_future_still_has_its_day(
    claim: str, day: date | None
) -> None:
    reference = time_reference(claim, SAT)
    assert (reference.day if reference else None) == day
