"""Quick draft mode: full-source writing (1 call, optional 1 expand) + 1 checker + code check.

Hard limits:
* Never re-fetches sources; uses up to 20,000 characters of each already-fetched article.
* Hard cap of 4 logical model calls (excluding retries/failovers inside ModelRouter).
* Brief retry on 503/429 before falling back to the secondary model in config.
* Never produces a list of claims if the writer fails; returns the real error instead.
* Always clearly labeled as not independently verified.
"""

from __future__ import annotations

import asyncio
import logging
import re
import time
from collections.abc import AsyncIterator, Sequence
from contextlib import asynccontextmanager
from datetime import datetime
from typing import Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field

from meridian.agents.a04_research.source_tiers import (
    TIER_LABELS,
    SourceTier,
    SourceTierConfig,
    classify_source_tier,
)
from meridian.agents.a12_writer.schemas import ArticleSentence, GeneratedArticle, Genre
from meridian.core import BudgetError, BudgetGovernor, BudgetLimits, Clock, SystemClock, uuid7
from meridian.evidence.quick_checks import check_quick_draft_numbers
from meridian.models import Message, ModelRouter, RetryPolicy, RouterError
from meridian.orchestration.orchestrator import default_prompt_registry
from meridian.orchestration.topic_news import DiscoveredNewsItem
from meridian.prompting import PromptRegistry, data_text
from meridian.schemas import MeridianModel

logger = logging.getLogger("meridian.quick_draft")

QUICK_DRAFT_ROLE = "quick_draft"
QUICK_CHECK_ROLE = "quick_check"
QUICK_DRAFT_MAX_SOURCE_CHARS = 20_000
QUICK_DRAFT_MAX_MODEL_CALLS = 4
QUICK_DRAFT_EXPAND_THRESHOLD = 0.70
# Include pacing, all retries, failover and JSON repairs in each wall-clock limit.
STAGE_LIMITS_S = {"writer": 60.0, "expand": 30.0, "checker": 30.0}
QUICK_DRAFT_RETRY = RetryPolicy(
    max_attempts=2,
    base_delay_s=2.0,
    max_delay_s=5.0,
    jitter_s=0.5,
)

_CITATION_CLEAN_RE = re.compile(r"\[\s*\d+(?:\s*[-–,;]\s*\d+)*\s*\]")


class RawQuickDraft(BaseModel):
    model_config = ConfigDict(extra="ignore")

    headline: str = ""
    paragraphs: list[str] = Field(default_factory=list)


class RawQuickExpand(BaseModel):
    model_config = ConfigDict(extra="ignore")

    missing_facts: list[str] = Field(default_factory=list)
    headline: str = ""
    paragraphs: list[str] = Field(default_factory=list)


class RawQuickIssue(BaseModel):
    model_config = ConfigDict(extra="ignore")

    location: str = ""
    category: str = "other"
    statement: str = ""
    issue: str = ""
    correction: str = ""
    is_real_problem: bool


class RawQuickCheck(BaseModel):
    model_config = ConfigDict(extra="ignore")

    issues: list[RawQuickIssue] = Field(default_factory=list)


class QuickSource(MeridianModel):
    number: int = Field(ge=1)
    article_id: UUID
    title: str
    url: str
    publisher: str
    author: str | None = None
    published_at: datetime | None = None
    source_tier: SourceTier = "unknown"
    tier_label: str = "Unknown source"
    chars_sent: int = 0
    chars_total: int = 0


class QuickCheckItem(MeridianModel):
    kind: Literal["checker", "number_check"]
    severity: Literal["warning", "error"] = "warning"
    location: str
    category: str = "other"
    statement: str
    issue: str
    correction: str | None = None
    cited_sources: list[int] = Field(default_factory=list)


class QuickDraftResult(MeridianModel):
    refused: bool = False
    refusal_reason: str | None = None
    topic: str
    genre: Genre
    angle: str = ""
    selected_article_ids: list[UUID] = Field(default_factory=list)
    headline: str = ""
    paragraphs: list[str] = Field(default_factory=list)
    sources: list[QuickSource] = Field(default_factory=list)
    check_items: list[QuickCheckItem] = Field(default_factory=list)
    word_count: int = 0
    initial_word_count: int = 0
    target_words: int = 200
    model_id: str | None = None
    checker_model_id: str | None = None
    checker_fallback_used: bool = False
    model_calls: int = 0
    total_attempts: int = 0
    expanded: bool = False
    expansion_attempted: bool = False
    expansion_reason: str = ""
    missing_facts: list[str] = Field(default_factory=list)
    duration_seconds: float = 0.0
    stage_seconds: dict[str, float] = Field(default_factory=dict)
    warnings: list[str] = Field(default_factory=list)
    article: GeneratedArticle | None = None


def _clean_paragraphs(raw_paragraphs: Sequence[str]) -> list[str]:
    out: list[str] = []
    for p in raw_paragraphs:
        cleaned = " ".join(p.split())
        if cleaned:
            out.append(cleaned)
    return out


def _count_body_words(paragraphs: Sequence[str]) -> int:
    """Count words in body paragraphs, ignoring inline citation brackets like [1, 2]."""
    text = " ".join(paragraphs)
    text = _CITATION_CLEAN_RE.sub(" ", text)
    return len(text.split())


def _build_quick_article(
    *,
    headline: str,
    paragraphs: Sequence[str],
    genre: Genre,
    model_id: str | None,
    clock: Clock,
    prompt_versions: dict[str, str],
) -> GeneratedArticle:
    sentences = [
        ArticleSentence(
            index=i,
            text=p,
            kind="attribution",  # not claim-verified; avoids requiring claim_ids
            claim_ids=[],
            evidence_ids=[],
        )
        for i, p in enumerate(paragraphs)
    ]
    return GeneratedArticle(
        article_id=uuid7(),
        event_id=None,
        version=1,
        genre=genre,
        headline=headline[:200],
        sentences=sentences,
        unknowns=["Not independently verified. Review the 'Check before publishing' list."],
        status="draft",
        model_ids=[model_id] if model_id else [],
        prompt_versions=prompt_versions,
        created_at=clock.now(),
    )


def _format_router_error(exc: Exception) -> str:
    if isinstance(exc, RouterError):
        return f"{exc.code.value}: {exc}"
    return f"{type(exc).__name__}: {exc}"


def _prepare_sources(
    selected_items: Sequence[DiscoveredNewsItem],
    *,
    max_source_chars: int,
    tier_config: SourceTierConfig | None,
) -> tuple[list[QuickSource], list[dict[str, object]], list[str]]:
    quick_sources: list[QuickSource] = []
    prompt_sources: list[dict[str, object]] = []
    sent_texts: list[str] = []
    for idx, item in enumerate(selected_items, start=1):
        sent = item.full_text[:max_source_chars]
        tier = classify_source_tier(item.url or item.publisher, tier_config)
        tier_label = TIER_LABELS[tier]
        quick_sources.append(
            QuickSource(
                number=idx,
                article_id=item.article_id,
                title=item.title,
                url=item.url,
                publisher=item.publisher,
                author=item.author,
                published_at=item.published_at,
                source_tier=tier,
                tier_label=tier_label,
                chars_sent=len(sent),
                chars_total=len(item.full_text),
            )
        )
        prompt_sources.append(
            {
                "number": idx,
                "publisher": data_text(item.publisher, limit=80),
                "tier_label": tier_label,
                "title": data_text(item.title, limit=200),
                "url": item.url,
                "text": sent,
            }
        )
        sent_texts.append(sent)
    return quick_sources, prompt_sources, sent_texts


async def generate_quick_draft(
    topic: str,
    selected_items: Sequence[DiscoveredNewsItem],
    router: ModelRouter,
    *,
    genre: Genre = "news",
    angle: str = "",
    words: int = 200,
    max_source_chars: int = QUICK_DRAFT_MAX_SOURCE_CHARS,
    max_model_calls: int = QUICK_DRAFT_MAX_MODEL_CALLS,
    retry_policy: RetryPolicy | None = None,
    prompts: PromptRegistry | None = None,
    governor: BudgetGovernor | None = None,
    clock: Clock | None = None,
    tier_config: SourceTierConfig | None = None,
) -> QuickDraftResult:
    """Draft a news article directly from full selected sources with a checker and number check."""
    if not selected_items:
        raise ValueError("select at least one discovered news item to generate a quick draft")
    if max_model_calls < 1:
        raise ValueError("max_model_calls must be >= 1")

    started = time.perf_counter()
    clk = clock or SystemClock()
    reg = prompts or default_prompt_registry()
    target_words = min(1000, max(50, int(words)))
    selected_ids = [item.article_id for item in selected_items]
    quick_sources, prompt_sources, sent_texts = _prepare_sources(
        selected_items, max_source_chars=max_source_chars, tier_config=tier_config
    )
    retry = retry_policy or QUICK_DRAFT_RETRY
    # Governor gives headroom for brief retries + fallback across the capped logical calls.
    gov = governor or BudgetGovernor(
        BudgetLimits(
            max_llm_calls=max_model_calls * 8,
            max_tokens=max(400_000, len(selected_items) * 25_000),
            max_tool_calls=0,
            max_depth=1,
            max_duration_s=180.0,
        ),
        name=f"quick-{uuid7()}",
        clock=clk,
    )

    warnings: list[str] = []
    calls_made = 0
    total_attempts = 0
    model_id: str | None = None
    checker_model_id: str | None = None
    checker_fallback_used = False
    expanded = False
    expansion_attempted = False
    expansion_reason = ""
    missing_facts: list[str] = []
    initial_word_count = 0
    stage_seconds: dict[str, float] = {}

    @asynccontextmanager
    async def stage(name: str) -> AsyncIterator[None]:
        limit = min(STAGE_LIMITS_S[name], gov.seconds_remaining())
        since = time.perf_counter()
        try:
            async with asyncio.timeout(limit):
                yield
        except TimeoutError as exc:
            raise BudgetError(f"Quick draft {name} timed out after {limit:.1f}s") from exc
        finally:
            stage_seconds[name] = round(time.perf_counter() - since, 2)
            logger.info("quick_draft %s took %.2fs", name, stage_seconds[name])

    logger.info(
        "quick_draft start topic=%r genre=%s target_words=%d sources=%d max_source_chars=%d",
        topic,
        genre,
        target_words,
        len(quick_sources),
        max_source_chars,
    )
    for src in quick_sources:
        truncated = src.chars_sent < src.chars_total
        logger.info(
            "quick_draft source [%d] %s (%s) chars=%d/%d%s",
            src.number,
            src.publisher,
            src.tier_label,
            src.chars_sent,
            src.chars_total,
            " [TRUNCATED]" if truncated else "",
        )

    def _finish_refused(reason: str) -> QuickDraftResult:
        return QuickDraftResult(
            refused=True,
            refusal_reason=reason,
            topic=topic,
            genre=genre,
            angle=angle.strip(),
            selected_article_ids=selected_ids,
            sources=quick_sources,
            word_count=0,
            initial_word_count=initial_word_count,
            target_words=target_words,
            model_id=model_id,
            checker_model_id=checker_model_id,
            checker_fallback_used=checker_fallback_used,
            model_calls=calls_made,
            total_attempts=total_attempts,
            expanded=expanded,
            expansion_attempted=expansion_attempted,
            expansion_reason=expansion_reason,
            missing_facts=missing_facts,
            duration_seconds=round(time.perf_counter() - started, 2),
            stage_seconds=stage_seconds,
            warnings=warnings,
        )

    writer_role = QUICK_DRAFT_ROLE if router.has_role(QUICK_DRAFT_ROLE) else "write_news"
    if not router.has_role(writer_role):
        return _finish_refused(
            f"No model route configured for '{QUICK_DRAFT_ROLE}' (or fallback 'write_news')."
        )

    # 1. Writer call
    rendered_draft = reg.render(
        "quick_draft",
        genre=genre,
        target_words=target_words,
        topic=data_text(topic, limit=250),
        angle=data_text(angle.strip(), limit=300) if angle.strip() else "",
        sources=prompt_sources,
    )
    prompt_versions = {"quick_draft": rendered_draft.prompt_id}
    writer_max_tokens = max(2048, target_words * 4 + 1000)
    calls_made += 1
    try:
        async with stage("writer"):
            draft_reply = await router.complete(
                writer_role,
                [Message("system", rendered_draft.system), Message("user", rendered_draft.user)],
                RawQuickDraft,
                gov,
                max_tokens=writer_max_tokens,
                temperature=0.2,
                retry=retry,
                max_repairs=1,
            )
    except (RouterError, BudgetError) as exc:
        return _finish_refused(_format_router_error(exc))

    total_attempts += draft_reply.llm_calls
    model_id = draft_reply.model.model_id
    headline = " ".join(draft_reply.value.headline.split())[:200]
    paragraphs = _clean_paragraphs(draft_reply.value.paragraphs)
    if draft_reply.failovers:
        warnings.append(
            f"Writer fell back to {model_id} after primary model error."
        )
    if draft_reply.repairs:
        warnings.append(f"Writer reply needed {draft_reply.repairs} format repair(s).")
    if not headline or not paragraphs:
        return _finish_refused(
            f"Writer model ({model_id}) returned an empty headline or article body."
        )

    word_count = _count_body_words(paragraphs)
    initial_word_count = word_count
    total_source_words = sum(len(s.split()) for s in sent_texts)
    has_unused_material = total_source_words > max(word_count * 1.4, word_count + 120)
    logger.info(
        "quick_draft writer model=%s words=%d/%d (%.0f%%) paragraphs=%d source_words=%d "
        "unused_material=%s headline=%r",
        model_id,
        word_count,
        target_words,
        (word_count / target_words * 100) if target_words else 0,
        len(paragraphs),
        total_source_words,
        has_unused_material,
        headline,
    )
    for idx, para in enumerate(paragraphs, start=1):
        logger.info("quick_draft writer p%d: %s", idx, para)

    # 2. Optional single expansion call if draft is under 70% of target and sources have more.
    expand_threshold = target_words * QUICK_DRAFT_EXPAND_THRESHOLD
    if word_count >= expand_threshold:
        expansion_reason = (
            f"skipped: initial draft ({word_count} words) met >= 70% of target ({target_words})"
        )
        logger.info("quick_draft expand %s", expansion_reason)
    elif not has_unused_material:
        expansion_reason = (
            f"skipped: sources had limited unused text ({total_source_words} source words)"
        )
        logger.info("quick_draft expand %s", expansion_reason)
    elif calls_made >= max_model_calls:
        expansion_reason = f"skipped: {max_model_calls}-call limit reached"
        logger.info("quick_draft expand %s", expansion_reason)
    else:
        expansion_attempted = True
        rendered_expand = reg.render(
            "quick_expand",
            genre=genre,
            target_words=target_words,
            topic=data_text(topic, limit=250),
            angle=data_text(angle.strip(), limit=300) if angle.strip() else "",
            current_words=word_count,
            current_headline=headline,
            current_paragraphs=paragraphs,
            sources=prompt_sources,
        )
        calls_made += 1
        logger.info(
            "quick_draft expand triggered (initial=%d < %.0f, source_words=%d)",
            word_count,
            expand_threshold,
            total_source_words,
        )
        try:
            async with stage("expand"):
                expand_reply = await router.complete(
                    writer_role,
                    [Message("system", rendered_expand.system), Message("user", rendered_expand.user)],
                    RawQuickExpand,
                    gov,
                    max_tokens=max(writer_max_tokens, target_words * 5 + 1500),
                    temperature=0.2,
                    retry=retry,
                    max_repairs=1,
                )
            total_attempts += expand_reply.llm_calls
            missing_facts = [
                " ".join(f.split())[:300]
                for f in expand_reply.value.missing_facts
                if f.strip()
            ][:25]
            exp_headline = " ".join(expand_reply.value.headline.split())[:200] or headline
            exp_paragraphs = _clean_paragraphs(expand_reply.value.paragraphs)
            exp_words = _count_body_words(exp_paragraphs)
            logger.info(
                "quick_draft expand model=%s missing_facts=%d words=%d->%d paragraphs=%d repairs=%d failovers=%d",
                expand_reply.model.model_id,
                len(missing_facts),
                word_count,
                exp_words,
                len(exp_paragraphs),
                expand_reply.repairs,
                expand_reply.failovers,
            )
            for idx, fact in enumerate(missing_facts, start=1):
                logger.info("quick_draft expand missing_fact[%d]: %s", idx, fact)
            for idx, para in enumerate(exp_paragraphs, start=1):
                logger.info("quick_draft expand p%d: %s", idx, para)
            if exp_paragraphs and exp_words > word_count:
                headline = exp_headline
                paragraphs = exp_paragraphs
                expansion_reason = (
                    f"adopted: grew from {word_count} to {exp_words} words "
                    f"using {len(missing_facts)} listed missing fact(s)"
                )
                word_count = exp_words
                model_id = expand_reply.model.model_id
                expanded = True
                prompt_versions["quick_expand"] = rendered_expand.prompt_id
                if expand_reply.failovers:
                    warnings.append(
                        f"Expansion fell back to {model_id} after primary model error."
                    )
            else:
                expansion_reason = (
                    f"not adopted: returned {exp_words} words vs initial {word_count} words"
                )
                logger.warning("quick_draft expand %s", expansion_reason)
        except (RouterError, BudgetError) as exc:
            err_msg = _format_router_error(exc)
            expansion_reason = f"failed: {err_msg}"
            logger.warning("quick_draft expand failed: %s", err_msg)
            warnings.append(f"Expansion call failed ({err_msg}); kept initial draft.")

    # 3. Checker call (still honoring hard logical call cap)
    check_items: list[QuickCheckItem] = []
    checker_role = QUICK_CHECK_ROLE if router.has_role(QUICK_CHECK_ROLE) else writer_role
    if calls_made < max_model_calls and router.has_role(checker_role):
        rendered_check = reg.render(
            "quick_check",
            source_count=len(prompt_sources),
            headline=headline,
            paragraphs=paragraphs,
            sources=prompt_sources,
        )
        calls_made += 1
        try:
            async with stage("checker"):
                check_reply = await router.complete(
                    checker_role,
                    [Message("system", rendered_check.system), Message("user", rendered_check.user)],
                    RawQuickCheck,
                    gov,
                    max_tokens=2048,
                    temperature=0.0,
                    retry=retry,
                    max_repairs=1,
                )
            total_attempts += check_reply.llm_calls
            checker_model_id = check_reply.model.model_id
            if check_reply.failovers:
                checker_fallback_used = True
                fallback_msg = (
                    f"Checker fell back to {checker_model_id} after primary model error. "
                    "This check is weaker than the primary model."
                )
                logger.warning("quick_draft %s", fallback_msg)
                warnings.append(fallback_msg)
            dropped_not_real = 0
            for item in check_reply.value.issues:
                if not item.is_real_problem:
                    dropped_not_real += 1
                    logger.info(
                        "quick_draft checker dropped non-problem [%s] %s",
                        item.location or "article",
                        " ".join(item.statement.split())[:120],
                    )
                    continue
                stmt = " ".join(item.statement.split())
                issue = " ".join(item.issue.split())
                if not stmt and not issue:
                    continue
                check_items.append(
                    QuickCheckItem(
                        kind="checker",
                        severity="warning",
                        location=" ".join(item.location.split()) or "article",
                        category=" ".join(item.category.split()).lower() or "other",
                        statement=stmt,
                        issue=issue,
                        correction=" ".join(item.correction.split()) or None,
                    )
                )
            if dropped_not_real:
                logger.info(
                    "quick_draft checker model=%s kept=%d dropped_not_real=%d",
                    checker_model_id,
                    len(check_items),
                    dropped_not_real,
                )
        except (RouterError, BudgetError) as exc:
            warnings.append(
                f"Automated checker failed ({_format_router_error(exc)}); "
                "only code number checks were performed."
            )
    elif calls_made >= max_model_calls:
        warnings.append(
            f"Skipped checker call because the {max_model_calls}-call limit was reached."
        )

    # 4. Deterministic code-only number check (no model call).
    for flag in check_quick_draft_numbers(headline, paragraphs, sent_texts):
        check_items.append(
            QuickCheckItem(
                kind="number_check",
                severity="error" if "does not match" in flag.reason else "warning",
                location=flag.location,
                category="citation" if "does not match" in flag.reason else "number",
                statement=flag.excerpt or flag.value,
                issue=flag.reason,
                correction=(
                    f"Verify '{flag.value}' directly against the cited source(s) before publishing."
                ),
                cited_sources=flag.cited_sources,
            )
        )

    article = _build_quick_article(
        headline=headline,
        paragraphs=paragraphs,
        genre=genre,
        model_id=model_id,
        clock=clk,
        prompt_versions=prompt_versions,
    )
    duration = round(time.perf_counter() - started, 2)
    logger.info(
        "quick_draft done words=%d/%d expanded=%s calls=%d attempts=%d check_items=%d duration=%.2fs",
        word_count,
        target_words,
        expanded,
        calls_made,
        total_attempts,
        len(check_items),
        duration,
    )
    return QuickDraftResult(
        refused=False,
        topic=topic,
        genre=genre,
        angle=angle.strip(),
        selected_article_ids=selected_ids,
        headline=headline,
        paragraphs=paragraphs,
        sources=quick_sources,
        check_items=check_items,
        word_count=word_count,
        initial_word_count=initial_word_count,
        target_words=target_words,
        model_id=model_id,
        checker_model_id=checker_model_id,
        checker_fallback_used=checker_fallback_used,
        model_calls=calls_made,
        total_attempts=total_attempts,
        expanded=expanded,
        expansion_attempted=expansion_attempted,
        expansion_reason=expansion_reason,
        missing_facts=missing_facts,
        duration_seconds=duration,
        stage_seconds=stage_seconds,
        warnings=warnings,
        article=article,
    )
