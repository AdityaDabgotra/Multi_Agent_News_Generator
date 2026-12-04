"""Date consistency: catch dates a model wrote that cannot be right.

Real observation (2026-12-02, prompt ``claim_extract@2``, qwen3:4b): the article said "on Tuesday",
the model wrote "on Tuesday, 2026-12-02", but 2026-12-02 is a Wednesday. The number-grounding check
deliberately ignores dates, so this needs its own deterministic check.

Only checks that can be decided by calendar arithmetic are made:

* a complete date (with year) that does not exist (``2026-02-30``);
* a weekday name written directly next to a complete date that is a different weekday.

Recognised date forms: ``2026-12-02``, ``2 December 2026``, ``2nd of December 2026``,
``December 2, 2026``. A problem that appears verbatim in ``source_text`` is the SOURCE's own error
and is not reported (a faithful claim must not be dropped because a newspaper mis-wrote a weekday).
Relative dates ("yesterday") and dates without a year are not judged.
"""

from __future__ import annotations

import re
from datetime import date

_WEEKDAY_NAMES = {
    "monday": 0, "mon": 0,
    "tuesday": 1, "tue": 1, "tues": 1,
    "wednesday": 2, "wed": 2,
    "thursday": 3, "thu": 3, "thur": 3, "thurs": 3,
    "friday": 4, "fri": 4,
    "saturday": 5, "sat": 5,
    "sunday": 6, "sun": 6,
}  # fmt: skip
_ACTUAL = ("Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday", "Sunday")
_MONTH_NUMBERS = {
    name: number
    for number, names in enumerate(
        [
            ("january", "jan"), ("february", "feb"), ("march", "mar"), ("april", "apr"),
            ("may",), ("june", "jun"), ("july", "jul"), ("august", "aug"),
            ("september", "sept", "sep"), ("october", "oct"), ("november", "nov"),
            ("december", "dec"),
        ],
        start=1,
    )
    for name in names
}  # fmt: skip

_MONTH = r"(?P<month>[A-Z][a-z]{2,8})\.?"
_DATE_FORMS = [
    re.compile(r"(?P<year>\d{4})-(?P<m>\d{2})-(?P<d>\d{2})\b"),
    re.compile(rf"\b(?P<d>\d{{1,2}})(?:st|nd|rd|th)?\s+(?:of\s+)?{_MONTH},?\s+(?P<year>\d{{4}})\b"),
    re.compile(rf"\b{_MONTH}\s+(?P<d>\d{{1,2}})(?:st|nd|rd|th)?,?\s+(?P<year>\d{{4}})\b"),
]
_WEEKDAY_WORD = (
    r"(?P<wd>Monday|Tuesday|Wednesday|Thursday|Friday|Saturday|Sunday"
    r"|Mon|Tues?|Wed|Thu(?:rs?)?|Fri|Sat|Sun)\.?"
)
_WEEKDAY_BEFORE = re.compile(rf"{_WEEKDAY_WORD}[\s,(]*$")
_WEEKDAY_AFTER = re.compile(rf"^[\s,]*\(?{_WEEKDAY_WORD}\b")
_WINDOW = 16  # characters looked at on each side of a date


def _parse(match: re.Match[str]) -> date:
    """Build the date; raises ``ValueError`` if it does not exist."""
    groups = match.groupdict()
    month = int(groups["m"]) if groups.get("m") else _MONTH_NUMBERS[groups["month"].lower()]
    return date(int(groups["year"]), month, int(groups["d"]))


def _appears_in(source_lower: str, weekday_word: str, date_text: str) -> bool:
    """True if the source already pairs this weekday word with this date text (either order)."""
    weekday, date_lower = weekday_word.lower(), date_text.lower()
    for pattern in (
        rf"{re.escape(weekday)}\.?[\s,(]*{re.escape(date_lower)}",
        rf"{re.escape(date_lower)}[\s,]*\(?{re.escape(weekday)}",
    ):
        if re.search(pattern, source_lower):
            return True
    return False


def date_problems(claim_text: str, source_text: str = "") -> list[str]:
    """Human-readable problems with complete dates in ``claim_text`` (empty list: nothing found)."""
    source_lower = source_text.lower()
    problems: list[str] = []
    for form in _DATE_FORMS:
        for match in form.finditer(claim_text):
            groups = match.groupdict()
            month_word = groups.get("month")
            if month_word is not None and month_word.lower() not in _MONTH_NUMBERS:
                continue  # e.g. "Tuesday 2 Wednesday 2026" is not a date
            try:
                parsed = _parse(match)
            except ValueError:
                problem = f"{match.group()} is not a real calendar date"
                if match.group().lower() not in source_lower:
                    problems.append(problem)
                continue
            before = _WEEKDAY_BEFORE.search(
                claim_text[max(0, match.start() - _WINDOW) : match.start()]
            )
            after = _WEEKDAY_AFTER.search(claim_text[match.end() : match.end() + _WINDOW])
            word = before or after
            if word is None:
                continue
            claimed = _WEEKDAY_NAMES[word.group("wd").lower()]
            if claimed == parsed.weekday():
                continue
            if _appears_in(source_lower, word.group("wd"), match.group()):
                continue  # the source itself pairs this weekday with this date
            problems.append(
                f"{word.group('wd')} written next to {match.group()}, "
                f"but that date is a {_ACTUAL[parsed.weekday()]}"
            )
    return problems
