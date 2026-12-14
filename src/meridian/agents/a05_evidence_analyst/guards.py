"""Deterministic checks applied to the model's stance (pure; no I/O, no model calls).

The model proposes a stance; these rules can only make it WEAKER or safer, never stronger. They
exist because a false "supports" is the most damaging error an evidence analyst can make (the
rule engine counts supporting groups), and small models are easily led by hedged or loosely
related text.
"""

from __future__ import annotations

import re
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import date

from meridian.agents.a05_evidence_analyst.schemas import FactCheck
from meridian.evidence import ungrounded_numbers
from meridian.schemas import Directness, SourceType, Stance

# Wording that makes a passage a report of a possibility, not a statement of fact. Lower-case
# "may" only: "May" is a month. Refutations legitimately contain "could not" / "may not", so the
# list for REFUTES is much shorter.
_SUPPORT_HEDGES = re.compile(
    r"\b(?:if|could|might|allegedly|alleged|reportedly|purportedly|unconfirmed|"
    r"rumou?rs?|rumou?red)\b",
    re.IGNORECASE,
)
_MODAL_MAY = re.compile(r"\bmay\b")  # case-sensitive on purpose
_REFUTE_HEDGES = re.compile(
    r"\b(?:allegedly|alleged|purportedly|unconfirmed|rumou?rs?|rumou?red)\b", re.IGNORECASE
)

_PRIMARY_SOURCES = frozenset(
    {SourceType.PRIMARY_OFFICIAL, SourceType.PRIMARY_ORIGINAL_REPORTING, SourceType.ACADEMIC}
)


_DAYS_AND_MONTHS = (
    "monday",
    "tuesday",
    "wednesday",
    "thursday",
    "friday",
    "saturday",
    "sunday",
    "january",
    "february",
    "april",
    "june",
    "july",
    "august",
    "september",
    "october",
    "november",
    "december",
)  # fmt: skip  ("may" and "march" are also ordinary words: left out on purpose)
_DAY_MONTH = re.compile(r"\b(" + "|".join(_DAYS_AND_MONTHS) + r")\b", re.IGNORECASE)


def ungrounded_day_names(claim_text: str, quote: str) -> list[str]:
    """Weekday and month names of the claim that the quote does not contain (English only)."""
    present = {m.group(1).lower() for m in _DAY_MONTH.finditer(quote)}
    wanted = dict.fromkeys(m.group(1).lower() for m in _DAY_MONTH.finditer(claim_text))
    return [name for name in wanted if name not in present]


# A claim that someone SAID something is about the act of saying it. A quote that only reports a
# related event (a later vote, a swearing-in) neither confirms nor denies that it was said.
_CLAIM_SPEECH = re.compile(
    r"\b(?:told|informed|said|says|stated|announced|declared|notified|wrote|vowed|warned|claimed|"
    r"denied|testified)\b",
    re.IGNORECASE,
)
_QUOTE_SPEECH = re.compile(
    r"\b(?:t[eo]ld|tells?|telling|inform(?:s|ed|ing)?|say(?:s|ing)?|said|stat(?:es|ed|ing)|statement|"
    r"announc\w+|declar\w+|notif\w+|wr[io]te\w*|vow\w*|warn\w*|claim(?:s|ed|ing)?|den(?:y|ies|ied|ying)|"
    r"testif\w+|confirm\w*|according to|call(?:s|ed) .{0,40}to)\b"
    # or the words themselves: at least four of them inside double quotation marks
    r'|["\u201c](?:[^"\u201c\u201d\s]+\s+){3,}[^"\u201c\u201d\s]+["\u201d]',
    re.IGNORECASE,
)


def is_speech_claim(claim_text: str) -> bool:
    """True if the claim is that somebody said something."""
    return bool(_CLAIM_SPEECH.search(claim_text))


def lacks_reported_speech(claim_text: str, quote: str) -> bool:
    """True if the claim is that something was said and the quote reports no saying (English)."""
    return is_speech_claim(claim_text) and not _QUOTE_SPEECH.search(quote)


# Wording that puts what follows in the future or in somebody's intention.
_NOT_YET = re.compile(
    r"\b(?:will announce|preparing to|prepares to"
    r"|(?:is|are|was) (?:set|due|expected|about|ready) to"
    r"|plans? to|intends? to|expected to)\b",
    re.IGNORECASE,
)


def only_foreseen(claim_text: str, quote: str) -> bool:
    """True if the claim states that something happened and the quote only foresees or intends it.

    Words of the claim (lower case, four letters or more, in any simple inflection) must appear
    after the forecast wording and not before it, so "X has formed a cabinet and is expected to be
    sworn in" keeps its stance."""
    marker = _NOT_YET.search(quote)
    if not marker or _NOT_YET.search(claim_text) or re.search(r"\bwill\b", claim_text):
        return False
    words = set(re.findall(r"\b[a-z]{4,}\b", claim_text)) - {"that", "have", "with"}
    stems = {re.sub(r"(?<=\w{4})(?:ing|ed|es|s)$", "", w) for w in words}
    if not stems:
        return False
    action = re.compile(rf"\b(?:{'|'.join(sorted(stems))})(?:e|es|ed|s|ing|ation)?\b")
    before, after = quote[: marker.start()].lower(), quote[marker.end() :].lower()
    return bool(action.search(after)) and not action.search(before)


_MONTH_NAMES = (
    "january|february|march|april|may|june|july|august|september|october|november|december"
)
_YEAR = r"((?:19|20)\d\d)"
_MONTH_YEAR = re.compile(rf"\b({_MONTH_NAMES})\s+(?:\d{{1,2}},?\s+)?{_YEAR}\b", re.IGNORECASE)
_DAY_MONTH_YEAR = re.compile(
    rf"\b\d{{1,2}}(?:st|nd|rd|th)?\s+({_MONTH_NAMES}),?\s+{_YEAR}\b", re.IGNORECASE
)
_NEGATION = re.compile(
    r"\b(?:not|no|never|false|fake|denied|denies|deny|untrue)\b|n[\u2019']t\b", re.IGNORECASE
)


def _months_of(text: str) -> set[tuple[str, str]]:
    found = [*_MONTH_YEAR.findall(text), *_DAY_MONTH_YEAR.findall(text)]
    return {(month.lower(), year) for month, year in found}


def agrees_on_date(claim_text: str, quote: str) -> bool:
    """True if the only figure of the claim is a month and year, and the quote states the same
    without any negation. Such a quote agrees about WHEN, so a small model calling it a refutation
    is more likely wrong than right. It is only lowered to context, never turned into support."""
    wanted = _months_of(claim_text)
    if not wanted or _NEGATION.search(quote) or _NEGATION.search(claim_text):
        return False
    numbers = set(re.findall(r"\d+", claim_text)) - {year for _, year in wanted}
    return not numbers and wanted <= _months_of(quote)


def stance_from_facts(facts: Sequence[FactCheck]) -> Stance | None:
    """The stance a fact checklist implies, or None when the model gave no checklist.

    A contradicted fact makes the passage a refutation; all facts found make it support; some
    found and the rest absent is context; nothing found at all is irrelevant.
    """
    if not facts:
        return None
    statuses = {f.status for f in facts}
    if "contradicted" in statuses:
        return Stance.REFUTES
    if statuses == {"found"}:
        return Stance.SUPPORTS
    if "found" in statuses:
        return Stance.CONTEXT
    return Stance.IRRELEVANT


def hedge_markers(quote: str, stance: Stance) -> list[str]:
    """Hedging words in ``quote`` that disqualify it as support (or, rarely, as refutation)."""
    if stance is Stance.SUPPORTS:
        found = [m.group(0).lower() for m in _SUPPORT_HEDGES.finditer(quote)]
        found += [m.group(0) for m in _MODAL_MAY.finditer(quote)]
    elif stance is Stance.REFUTES:
        found = [m.group(0).lower() for m in _REFUTE_HEDGES.finditer(quote)]
    else:
        found = []
    return list(dict.fromkeys(found))


def cap_directness(claimed: Directness, source_type: SourceType) -> Directness:
    """Only a primary source can be primary evidence; a model cannot promote a news report."""
    if claimed is Directness.PRIMARY and source_type not in _PRIMARY_SOURCES:
        return Directness.DIRECT_SECONDARY
    return claimed


@dataclass(frozen=True)
class GuardResult:
    stance: Stance
    directness: Directness
    notes: tuple[str, ...]


_WEEKDAY_NAMES = ("monday", "tuesday", "wednesday", "thursday", "friday", "saturday", "sunday")
_NAME_NUMBER = re.compile(r"\b([A-Za-z]{2,})-(\d+)\b")  # Chandrayaan-3, COVID-19


def _days_not_dated_by_page(
    days: list[str], quote: str, published_on: date | None, page_text: str
) -> list[str]:
    """Weekdays of the claim that neither the quote nor its page accounts for.

    News quotes rarely repeat the day. A quote that names NO weekday is accepted if its page was
    published on the claimed weekday or up to two days after, or the page names that weekday
    somewhere. A quote that names another weekday is never accepted."""
    if any(re.search(rf"\b{d}\b", quote, re.IGNORECASE) for d in _WEEKDAY_NAMES):
        return days
    left = []
    for day in days:
        lower = day.lower()
        if lower not in _WEEKDAY_NAMES:  # a month: the page does not settle that
            left.append(day)
            continue
        soon_after = published_on is not None and (
            (published_on.weekday() - _WEEKDAY_NAMES.index(lower)) % 7 <= 2
        )
        if not soon_after and not re.search(rf"\b{lower}\b", page_text, re.IGNORECASE):
            left.append(day)
    return left


def _numbers_not_from_names(missing: list[str], claim_text: str, quote: str) -> list[str]:
    """The "3" of "Chandrayaan-3" is part of a name: a quote saying "the lander" need not repeat it.

    It stays required if the quote gives the same name with another number (Chandrayaan-2)."""
    for name, number in _NAME_NUMBER.findall(claim_text):
        others = re.findall(rf"\b{name}-(\d+)\b", quote, re.IGNORECASE)
        elsewhere = re.search(rf"(?<![\w.-]){number}(?![\w])", _NAME_NUMBER.sub(" ", claim_text))
        if not elsewhere and all(o == number for o in others):
            missing = [m for m in missing if m != number]
    return missing


def apply_guards(
    stance: Stance,
    *,
    claim_text: str,
    quote: str,
    directness: Directness,
    source_type: SourceType,
    published_on: date | None = None,
    page_text: str = "",
) -> GuardResult:
    """Weaken ``stance`` when the quote cannot carry it; cap ``directness`` by source type."""
    notes: list[str] = []
    capped = cap_directness(directness, source_type)
    if capped is not directness:
        notes.append(
            f"directness lowered from {directness.value} to {capped.value}: "
            f"{source_type.value} is not a primary source type"
        )
    final = stance
    hedges = hedge_markers(quote, stance)
    if hedges:
        final = Stance.CONTEXT
        notes.append(f"stance {stance.value} lowered to context: hedged wording {hedges}")
    elif stance is Stance.REFUTES and agrees_on_date(claim_text, quote):
        final = Stance.CONTEXT
        notes.append("stance refutes lowered to context: the quote gives the claim's own date")
    elif stance is Stance.SUPPORTS and only_foreseen(claim_text, quote):
        final = Stance.CONTEXT
        notes.append("stance supports lowered to context: the quote only foresees or intends it")
    elif stance in (Stance.SUPPORTS, Stance.REFUTES) and lacks_reported_speech(claim_text, quote):
        final = Stance.CONTEXT
        notes.append(
            f"stance {stance.value} lowered to context: the claim is that something was said, "
            "and the quote reports nobody saying anything"
        )
    elif stance is Stance.SUPPORTS:
        days = _days_not_dated_by_page(
            ungrounded_day_names(claim_text, quote), quote, published_on, page_text
        )
        if days:
            final = Stance.CONTEXT
            notes.append(
                "stance supports lowered to context: day or month names of the claim are not in "
                "the quote: " + ", ".join(days)
            )
        missing = _numbers_not_from_names(ungrounded_numbers(claim_text, quote), claim_text, quote)
        if missing and final is stance:
            final = Stance.CONTEXT
            notes.append(
                "stance supports lowered to context: numbers of the claim are not in the quote: "
                + ", ".join(missing)
            )
    return GuardResult(final, capped, tuple(notes))
