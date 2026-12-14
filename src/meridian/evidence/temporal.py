"""Is old reporting being presented as current? (pure date arithmetic; English words, no model).

A claim that says "today", "on Sunday" or gives a date points at a day. If every dated page that
supports it was published BEFORE that day, those pages cannot be reporting that event: the usual
cause is an old story presented as new. This is the only temporal problem checked here. Superseded
figures and missing qualifiers are not detected.
"""

from __future__ import annotations

import re
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import date, timedelta
from typing import Literal

from meridian.evidence.dates import _DATE_FORMS, _parse
from meridian.schemas import TemporalFlag


@dataclass(frozen=True, slots=True)
class TimeReference:
    day: date  # the day the claim points at
    phrase: str  # the words it was read from
    kind: Literal["relative", "explicit"]
    slack_days: int  # reports this much earlier are still about it (time zones, "this week")


# phrase pattern -> (days back from the day the claim was made, slack)
_RELATIVE: tuple[tuple[str, int, int], ...] = (
    (r"yesterday|last night", 1, 1),
    (r"today|tonight|this (?:morning|afternoon|evening)", 0, 1),
    (r"last week", 7, 7),
    (r"this week", 0, 7),
    (r"this month", 0, 31),
    (r"just now|breaking", 0, 3),
)
_WEEKDAYS = ("Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday", "Sunday")
_FUTURE = re.compile(r"\b(?:will|shall|plans? to|expected to|set to|next)\b", re.IGNORECASE)


def _explicit(claim_text: str) -> tuple[date, str] | None:
    found: list[tuple[date, str]] = []
    for form in _DATE_FORMS:
        for match in form.finditer(claim_text):
            try:
                found.append((_parse(match), match.group()))
            except (KeyError, ValueError):  # not a month name, or no such day
                continue
    return max(found) if found else None


_REPORTED = re.compile(r"\b(?:said|announced|told|stated|declared|confirmed)\b", re.IGNORECASE)


def _about_the_future(claim_text: str, phrase_at: int) -> bool:
    """True if the time wording may belong to something that has not happened yet.

    Future wording is harmless only when a past saying comes before it and the time wording comes
    before it too: "Vale said on Saturday the pact will cut tariffs" is about Saturday."""
    future = _FUTURE.search(claim_text)
    if not future:
        return False
    said = _REPORTED.search(claim_text[: future.start()])
    return not (said and phrase_at < future.start())


def time_reference(claim_text: str, as_of: date) -> TimeReference | None:
    """The day a claim points at, read on ``as_of`` (the day the claim was made)."""
    found = _point_in_time(claim_text, as_of)
    if found is None or _about_the_future(claim_text, claim_text.find(found.phrase)):
        return None
    return found


def _point_in_time(claim_text: str, as_of: date) -> TimeReference | None:
    explicit = _explicit(claim_text)
    if explicit:
        return TimeReference(explicit[0], explicit[1], "explicit", 1)
    for pattern, back, slack in _RELATIVE:
        match = re.search(rf"\b(?:{pattern})\b", claim_text, re.IGNORECASE)
        if match:
            return TimeReference(as_of - timedelta(days=back), match.group(), "relative", slack)
    for number, name in enumerate(_WEEKDAYS):
        if re.search(rf"\b{name}\b", claim_text):
            back = (as_of.weekday() - number) % 7
            return TimeReference(as_of - timedelta(days=back), name, "relative", 1)
    return None


def temporal_flags(
    reference: TimeReference | None, support_dates: Sequence[date | None]
) -> frozenset[TemporalFlag]:
    """Flag a claim whose support is all older than the day it points at.

    One undated or recent supporting page is enough to raise no flag: absence of a date is not
    evidence of age."""
    if reference is None or not support_dates or any(d is None for d in support_dates):
        return frozenset()
    newest = max(d for d in support_dates if d is not None)
    if newest >= reference.day - timedelta(days=reference.slack_days):
        return frozenset()
    if reference.kind == "explicit":
        return frozenset({TemporalFlag.PERIOD_MISMATCH})
    return frozenset({TemporalFlag.OLD_AS_NEW})
