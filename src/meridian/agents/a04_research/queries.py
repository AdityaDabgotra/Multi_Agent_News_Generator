"""Deterministic search queries for a claim (no model involved)."""

from __future__ import annotations

import re
from collections.abc import Sequence

from meridian.agents.a02_planner.schemas import ClaimPlan
from meridian.schemas import Evidence, SourceType, Stance

_WORD = re.compile(r"[\w'\u2019-]+", re.UNICODE)
_STOP = frozenset(
    [
        "that",
        "this",
        "with",
        "from",
        "have",
        "been",
        "were",
        "will",
        "would",
        "could",
        "should",
        "their",
        "there",
        "which",
        "about",
        "after",
        "before",
        "while",
        "where",
        "when",
        "what",
        "than",
        "then",
        "them",
        "they",
        "also",
        "into",
        "over",
        "only",
        "more",
        "most",
        "such",
        "some",
        "said",
        "says",
        "say",
        "has",
        "had",
        "its",
        "was",
        "are",
        "for",
        "and",
        "the",
        "but",
        "not",
        "you",
        "your",
        "our",
        "out",
        "can",
        "may",
        "might",
        "been",
        "being",
        "does",
        "did",
        "done",
        "very",
        "just",
        "like",
        "both",
        "each",
        "other",
        "another",
        "because",
        "through",
        "during",
        "against",
        "between",
        "under",
    ]
)
MAX_QUERY_CHARS = 250
MAX_KEYWORDS = 8
SUFFIXES = ("official statement", "denied", "confirmed", "report")


def _clip(text: str) -> str:
    if len(text) <= MAX_QUERY_CHARS:
        return text
    cut = text.rfind(" ", 0, MAX_QUERY_CHARS)
    return text[: cut if cut > 0 else MAX_QUERY_CHARS]


def keywords(claim_text: str) -> list[str]:
    """Distinct content words and numbers of the claim, in order (at most ``MAX_KEYWORDS``)."""
    found: list[str] = []
    for token in _WORD.findall(claim_text):
        word = token.strip("'\u2019-")
        lower = word.lower()
        keep = (len(word) >= 4 and lower not in _STOP) or any(c.isdigit() for c in word)
        if keep and lower not in (w.lower() for w in found):
            found.append(word)
        if len(found) == MAX_KEYWORDS:
            break
    return found


# Step 7: queries that look for reasons the claim is WRONG (templates; no model).
CHALLENGE_SUFFIXES = ("false", "correction retraction", "denies disputed", "fact check")


def build_challenge_queries(
    claim_text: str, count: int, used: list[str], *, plan: ClaimPlan | None = None
) -> list[str]:
    """Up to ``count`` refutation-seeking queries that have not been searched yet."""
    if count < 1:
        raise ValueError("count must be at least 1")
    base = " ".join(keywords(claim_text)) or _clip(" ".join(claim_text.split()))
    seen = {u.lower() for u in used}
    candidates: list[str] = []
    if plan is not None:
        for angle in plan.refutation_angles:
            angle_words = keywords(angle)
            query = _clip(f"{base} {' '.join(angle_words)}" if angle_words else angle)
            if query:
                candidates.append(query)
    candidates.extend(f"{base} {suffix}" for suffix in CHALLENGE_SUFFIXES)
    unique: list[str] = []
    for query in candidates:
        low = query.lower()
        if query and low not in seen and low not in (u.lower() for u in unique):
            unique.append(query)
        if len(unique) == count:
            break
    return unique


def build_queries(claim_text: str, count: int, *, plan: ClaimPlan | None = None) -> list[str]:
    """Up to ``count`` distinct queries: the claim itself, its keywords, plan targets, then
    suffixes that steer toward primary statements, denials, confirmations and reports."""
    if count < 1:
        raise ValueError("count must be at least 1")
    cleaned = _clip(" ".join(claim_text.split()))
    words = keywords(claim_text)
    base = " ".join(words)
    candidates = [cleaned]
    if base:
        candidates.append(base)
    if plan is not None:
        ordered_questions = sorted(plan.questions, key=lambda q: not q.must_answer)
        for q in ordered_questions:
            q_words = keywords(q.question)
            q_query = _clip(" ".join(q_words) if q_words else " ".join(q.question.split()))
            if q_query:
                candidates.append(q_query)
        for target in plan.primary_targets:
            cleaned_target = " ".join(target.split())
            if not cleaned_target:
                continue
            candidates.append(_clip(f"{base} {cleaned_target}" if base else cleaned_target))
    if base:
        candidates.extend(f"{base} {suffix}" for suffix in SUFFIXES)
    unique: list[str] = []
    for query in candidates:
        if query and query.lower() not in (u.lower() for u in unique):
            unique.append(query)
    return unique[:count]


def answered_questions(
    plan: ClaimPlan, evidence: Sequence[Evidence]
) -> tuple[list[str], set[SourceType]]:
    """Return IDs of planned questions answered by decisive verified evidence and seen types.

    For LLM-generated questions, a decisive quote matching the question's expected source types
    and content keywords answers the question (with a rubric fallback for the first question).
    For deterministic template questions, question ``k`` requires at least ``k`` distinct
    origin groups (or explicit keyword match) among matching source types so a single source
    cannot satisfy every rubric question on its own.
    """
    decisive = [e for e in evidence if e.stance in (Stance.SUPPORTS, Stance.REFUTES)]
    seen_types = {e.evidence_type for e in decisive}
    answered: list[str] = []
    for idx, question in enumerate(plan.questions, start=1):
        q_words = [w.lower() for w in keywords(question.question)]
        expected = set(question.evidence_types)
        matching = [item for item in decisive if not expected or item.evidence_type in expected]
        if not matching:
            continue
        distinct_origins = {item.origin_group_id or item.source_id for item in matching}
        has_kw_match = any(
            not q_words or any(word in item.excerpt.lower() for word in q_words)
            for item in matching
        )
        if plan.plan_source == "llm":
            ok = has_kw_match or idx == 1
        else:
            ok = idx == 1 or len(distinct_origins) >= idx or has_kw_match
        if ok:
            answered.append(question.question_id)
    return answered, seen_types
