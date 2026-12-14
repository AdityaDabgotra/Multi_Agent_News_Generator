"""Who a page says its information came from (pure; English word patterns, no model).

Text reuse cannot see that two differently worded pages rest on one source. Two cheap signals can:

* the page names another news outlet as its source ("according to Reuters", "told CNN", "(AP)"),
* a supporting or refuting quote is somebody's own statement ("Vale said ...").

This is a word list, not understanding. It misses pronouns ("he said"), outlets that are not listed
and most phrasings; what it does find is listed with the origin so a person can check it.
"""

from __future__ import annotations

import re

# outlet -> (names as written in running text, its domains)
OUTLETS: dict[str, tuple[tuple[str, ...], tuple[str, ...]]] = {
    "Reuters": (("Reuters",), ("reuters.com",)),
    "Associated Press": (("Associated Press", "AP"), ("apnews.com",)),
    "AFP": (("Agence France-Presse", "AFP"), ("afp.com",)),
    "Bloomberg": (("Bloomberg",), ("bloomberg.com",)),
    "BBC": (("BBC",), ("bbc.com", "bbc.co.uk")),
    "CNN": (("CNN",), ("cnn.com",)),
    "NBC News": (("NBC News",), ("nbcnews.com",)),
    "New York Times": (("New York Times",), ("nytimes.com",)),
    "Washington Post": (("Washington Post",), ("washingtonpost.com",)),
    "Al Jazeera": (("Al Jazeera",), ("aljazeera.com",)),
    "Times of Israel": (("Times of Israel",), ("timesofisrael.com",)),
    "Jerusalem Post": (("Jerusalem Post",), ("jpost.com",)),
    "Haaretz": (("Haaretz",), ("haaretz.com",)),
    "PTI": (("Press Trust of India", "PTI"), ("ptinews.com",)),
    "ANI": (("ANI",), ("aninews.in",)),
    # Wikipedia and sites that republish or rewrite it: rewording defeats the text-reuse check
    "Wikipedia": (
        ("Wikipedia",),
        (
            "wikipedia.org",
            "kiddle.co",
            "wikiwand.com",
            "handwiki.org",
            "owiki.org",
            "bharatpedia.org",
            "alegsaonline.com",
            "nina.az",
            "nucleos.com",
        ),
    ),
}
_DATELINE_CHARS = 400
_SPEECH = (
    r"(?:said|says|announced|announces|wrote|stated|declared|confirmed|told|informed|informs|vowed)"
)
# a quote about the announcing itself, without "X said" ("Vale made the announcement ...")
_ANNOUNCING = re.compile(r"\b(?:announc\w+|saying|statement)\b", re.IGNORECASE)
# "Gadi Vale said", "Vale, the party leader, announced", "according to Gadi Vale"
_NAME = r"[A-Z][a-z][\w\u2019'-]*"
_SPEAKER = re.compile(rf"\b({_NAME})(?:,[^,.;]{{1,80}},)?\s+(?:has\s+|had\s+|also\s+)?{_SPEECH}\b")
_ACCORDING = re.compile(rf"\b[Aa]ccording to (?:{_NAME}\s+){{0,2}}({_NAME})")
# capitalised words that can stand before "said" without naming anybody
_NOT_NAMES = frozenset(
    (
        "He She They It We You The This That These Those But And Who Which What Police Officials "
        + "Sources Monday Tuesday Wednesday Thursday Friday Saturday Sunday January February March "
        + "April May June July August September October November December"
    ).split()
)


def outlet_of_domain(domain: str) -> str | None:
    for outlet, (_, domains) in OUTLETS.items():
        if any(domain == d or domain.endswith(f".{d}") for d in domains):
            return outlet
    return None


def _cites(name: str, passage: str) -> bool:
    n = rf"(?:[Tt]he )?{re.escape(name)}(?![\w-])"
    patterns = (
        rf"\b(?:[Aa]ccording to|told|reported by|reported in|cited by|[Ii]n an interview with) {n}",
        rf"(?<![\w-]){re.escape(name)}(?: News)?(?: first| also)? report(?:ed|s)\b",
    )
    return any(re.search(p, passage) for p in patterns)


def cited_outlets(page_text: str, passages: list[str]) -> set[str]:
    """Outlets the page rests on: named as a source in ``passages``, or in a wire dateline."""
    found = {
        outlet
        for outlet, (names, _) in OUTLETS.items()
        if any(_cites(name, p) for name in names for p in passages)
    }
    head = page_text[:_DATELINE_CHARS]
    for outlet in ("Reuters", "Associated Press", "AFP", "PTI", "ANI"):
        if any(f"({name})" in head for name in OUTLETS[outlet][0]):
            found.add(outlet)
    return found


def speaker_of(quote: str) -> str | None:
    """The one person or body whose statement the quote reports, or None if unclear."""
    names = {m.group(1) for p in (_SPEAKER, _ACCORDING) for m in p.finditer(quote)}
    names -= _NOT_NAMES
    names = {n.removesuffix("\u2019s").removesuffix("'s") for n in names}
    return names.pop() if len(names) == 1 else None


def shared_speaker(quotes: list[str]) -> str | None:
    """The one person whose statement ALL the quotes of a page report, or None.

    A quote with no "X said" still belongs to X if it names X and is about the announcement."""
    speakers = [speaker_of(q) for q in quotes]
    named = {s for s in speakers if s}
    if len(named) != 1:
        return None
    one = named.pop()
    for quote, speaker in zip(quotes, speakers, strict=True):
        if speaker is None and not (one in quote and _ANNOUNCING.search(quote)):
            return None
    return one


def paragraph_of(page_text: str, quote: str) -> str:
    """The paragraph holding ``quote`` (the quote itself if it cannot be located)."""
    at = page_text.find(quote)
    if at < 0:
        return quote
    start = page_text.rfind("\n", 0, at) + 1
    end = page_text.find("\n", at + len(quote))
    return page_text[start : end if end >= 0 else len(page_text)]
