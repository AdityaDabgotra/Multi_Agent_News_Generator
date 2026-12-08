"""Deterministic checks applied to the model's stance (pure; no I/O, no model calls).

The model proposes a stance; these rules can only make it WEAKER or safer, never stronger. They
exist because a false "supports" is the most damaging error an evidence analyst can make (the
rule engine counts supporting groups), and small models are easily led by hedged or loosely
related text.
"""

from __future__ import annotations

import re
from dataclasses import dataclass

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


def apply_guards(
    stance: Stance,
    *,
    claim_text: str,
    quote: str,
    directness: Directness,
    source_type: SourceType,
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
    elif stance is Stance.SUPPORTS:
        missing = ungrounded_numbers(claim_text, quote)
        if missing:
            final = Stance.CONTEXT
            notes.append(
                "stance supports lowered to context: numbers of the claim are not in the quote: "
                + ", ".join(missing)
            )
    return GuardResult(final, capped, tuple(notes))
