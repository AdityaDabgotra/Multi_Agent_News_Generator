"""Topic-to-News Discovery, Summarization, Multi-Source Synthesis/Polishing, and Pitching."""

from __future__ import annotations

import os
import re
import tempfile
from collections import Counter
from collections.abc import Sequence
from datetime import date, datetime
from pathlib import Path
from typing import Literal, Protocol
from urllib.parse import urlsplit
from uuid import UUID

from pydantic import Field

from meridian.agents import AgentContext
from meridian.agents.a03_claim_extractor import ClaimExtractionInput, ClaimExtractorAgent
from meridian.agents.a04_reader.agent import relevance
from meridian.agents.a04_research.ports import (
    FetchFailed,
    FetchPort,
    SearchFailed,
    SearchItem,
    SearchPort,
)
from meridian.agents.a04_research.selection import (
    DEFAULT_SKIP_DOMAINS,
    classify_source,
    domain_of,
    select_urls,
)
from meridian.agents.a05_evidence_analyst import (
    EvidenceAnalysisInput,
    EvidenceAnalystAgent,
    PassageRef,
)
from meridian.agents.a12_writer import Genre, LedgerEntry
from meridian.agents.a17_summarizer import (
    NewsSummarizerAgent,
    SummarizeInput,
    extract_byline_author,
)
from meridian.agents.a18_pitcher import (
    NewsPitch,
    PitchInput,
    PublisherPitchAgent,
    PublisherProfile,
    render_pitch_markdown,
)
from meridian.agents.a19_claim_grouper import ClaimGrouperAgent, GroupInput
from meridian.agents.a19_claim_grouper.agent import GROUP_ROLE
from meridian.core import (
    PROFILES,
    BudgetGovernor,
    BudgetLimits,
    Clock,
    SystemClock,
    uuid7,
)
from meridian.db import SqliteCaseStore
from meridian.evidence import SourceDocument, analyze_lineage
from meridian.evidence.quotes import sentence_spans
from meridian.models import ModelRouter
from meridian.orchestration.editorial import EditorialResult, run_editorial_pipeline
from meridian.orchestration.orchestrator import default_prompt_registry, node_idempotency_key
from meridian.prompting import PromptRegistry
from meridian.schemas import (
    AgentTask,
    BudgetSlice,
    Claim,
    ClaimType,
    ConfidenceMeta,
    Directness,
    Evidence,
    GeneratedArticle,
    Impact,
    MeridianModel,
    Snapshot,
    Stance,
    VerificationStatus,
)
from meridian.security import UrlBlocked, validate_url
from meridian.synthesis import ResearchFacts, build_verification
from meridian.verification import default_policy

_QUERY_CLEAN_RE = re.compile(r"\s+")

MIN_PASSAGE_RELEVANCE = 0.25  # share of the claim's words; a cheap pre-filter, not a judgement
PASSAGES_PER_SOURCE = 2
MAX_PASSAGES_PER_DRAFT = 40  # bounds model calls; claims beyond it are marked incomplete


class DiscoveredNewsItem(MeridianModel):
    article_id: UUID
    snapshot_id: UUID
    snapshot_ref: str
    snapshot_sha256: str
    title: str
    url: str
    publisher: str
    author: str | None = None
    published_at: datetime | None = None
    full_text: str
    summary: str | None = None
    snapshot: Snapshot | None = None  # needed to check other articles' claims against this one
    key_points: list[str] = Field(default_factory=list)


class TopicDiscoveryResult(MeridianModel):
    topic: str
    queries: list[str] = Field(default_factory=list)
    items: list[DiscoveredNewsItem] = Field(default_factory=list)
    skipped: dict[str, int] = Field(default_factory=dict)
    warnings: list[str] = Field(default_factory=list)


class TopicNewsPackage(MeridianModel):
    topic: str
    selected_article_ids: list[UUID] = Field(default_factory=list)
    ledger: list[LedgerEntry] = Field(default_factory=list)
    editorial: EditorialResult
    warnings: list[str] = Field(default_factory=list)


class PitchDeliveryPort(Protocol):
    async def send(
        self, target: PublisherProfile, pitch: NewsPitch, article: GeneratedArticle
    ) -> str: ...


class PitchDeliveryOutcome(MeridianModel):
    pitch: NewsPitch
    status: Literal["packet_saved", "delivered", "blocked", "failed"]
    packet_path: str | None = None
    detail: str = ""


_SKIP_WORDS = {
    "home_page": "were site front pages",
    "fetch_failed": "could not be opened (the site may block automated readers)",
    "too_little_text": "had too little text",
}
_HOME_PAGE_NAMES = frozenset({"", "home", "index", "default"})


def _is_home_page(url: str) -> bool:
    """A site's front page or its index file: a list of links and tickers, not one article."""
    parts = urlsplit(url)
    path = parts.path.strip("/").casefold()
    name = path.rsplit(".", 1)[0] if path.endswith((".html", ".htm", ".php", ".aspx")) else path
    return not parts.query and name in _HOME_PAGE_NAMES


def describe_sources(claim: Claim, evidence: Sequence[Evidence]) -> list[str]:
    """One line per passage: who said it, how it bears on the claim, and the words used."""
    lines: list[str] = []
    for item in evidence:
        quote = " ".join(item.excerpt.split())
        if len(quote) > 140:
            quote = quote[:137] + "..."
        own = " (where the claim came from)" if item.article_id == claim.article_id else ""
        lines.append(f"{item.publisher}{own}: {item.stance.value}: {quote}")
    return lines


def _title_from_text(text: str, fallback: str) -> str:
    for line in text.splitlines():
        cleaned = " ".join(line.split())
        if len(cleaned) >= 6:
            return cleaned[:200]
    return fallback[:200] or "Untitled News"


async def discover_topic_news(
    topic: str,
    *,
    search: SearchPort,
    fetch: FetchPort,
    max_results: int = 10,
    max_pages: int = 5,
    date_to: date | None = None,
    exclude_fact_check: bool = False,
    min_text_chars: int = 150,
    skip_domains: Sequence[str] = DEFAULT_SKIP_DOMAINS,
    clock: Clock | None = None,
) -> TopicDiscoveryResult:
    """Scan the web for existing news on a topic and fetch full articles with author & date."""
    cleaned_topic = _QUERY_CLEAN_RE.sub(" ", topic).strip()
    if len(cleaned_topic) < 3:
        raise ValueError("topic must be at least 3 characters")

    queries = [f"{cleaned_topic} news", cleaned_topic]
    if max_pages > 4:  # blocked sites and one-per-domain need a wider pool of candidates
        queries += [f"{cleaned_topic} latest", f"{cleaned_topic} statement reaction"]
        max_results = max(max_results, min(20, max_pages * 3))
    seen_urls: set[str] = set()
    domain_counts: Counter[str] = Counter()
    items: list[DiscoveredNewsItem] = []
    skipped_counts: dict[str, int] = {}
    warnings: list[str] = []
    total_hits = 0

    for query in queries:
        if len(items) >= max_pages:
            break
        try:
            raw_hits: list[SearchItem] = await search.search(
                query, max_results=max_results, date_to=date_to
            )
        except SearchFailed as exc:
            warnings.append(f"search failed for {query!r}: {exc.code}: {exc.detail}")
            if not exc.retryable:
                break
            continue

        total_hits += len(raw_hits)
        articles = [hit for hit in raw_hits if not _is_home_page(hit.url)]
        if len(articles) < len(raw_hits):
            skipped_counts["home_page"] = (
                skipped_counts.get("home_page", 0) + len(raw_hits) - len(articles)
            )

        chosen, left_out = select_urls(
            articles,
            seen_urls=seen_urls,
            domain_counts=domain_counts,
            max_per_domain=1,
            limit=max(1, (max_pages - len(items)) * 3),
            skip_domains=skip_domains,
            exclude_fact_check=exclude_fact_check,
        )
        for reason, cnt in left_out.items():
            skipped_counts[reason] = skipped_counts.get(reason, 0) + cnt

        for hit in chosen:
            if len(items) >= max_pages:
                break
            seen_urls.add(hit.url)
            domain = domain_of(hit.url)
            domain_counts[domain] += 1
            try:
                doc = await fetch.fetch(hit.url)
            except FetchFailed as exc:
                warnings.append(f"fetch skipped for {hit.url}: {exc.code}")
                skipped_counts["fetch_failed"] = skipped_counts.get("fetch_failed", 0) + 1
                continue
            if _is_home_page(doc.snapshot.final_url):  # a deep link that redirected there
                skipped_counts["home_page"] = skipped_counts.get("home_page", 0) + 1
                continue
            if len(doc.text.strip()) < min_text_chars:
                skipped_counts["too_little_text"] = skipped_counts.get("too_little_text", 0) + 1
                continue
            snap = doc.snapshot
            author = snap.author or extract_byline_author(doc.text)
            published = snap.published_at or hit.published_at
            title = snap.title or hit.title or _title_from_text(doc.text, domain)
            items.append(
                DiscoveredNewsItem(
                    article_id=uuid7(),
                    snapshot_id=snap.snapshot_id,
                    snapshot_ref=snap.text_ref,
                    snapshot_sha256=snap.text_sha256,
                    snapshot=snap,
                    title=title[:300],
                    url=snap.final_url,
                    publisher=domain or "unknown",
                    author=author,
                    published_at=published,
                    full_text=doc.text,
                )
            )

    if not items:
        if total_hits == 0 and not warnings:
            warnings.append("the search returned no results for this topic")
        if skipped_counts:
            parts = ", ".join(
                f"{n} {_SKIP_WORDS.get(k, k)}" for k, n in sorted(skipped_counts.items())
            )
            warnings.append(f"{total_hits} result(s) found, none usable: {parts}")

    return TopicDiscoveryResult(
        topic=cleaned_topic,
        queries=queries,
        items=items,
        skipped=skipped_counts,
        warnings=warnings,
    )


async def summarize_discovered_item(
    item: DiscoveredNewsItem,
    router: ModelRouter,
    *,
    max_points: int = 4,
    deterministic_only: bool = False,
    prompts: PromptRegistry | None = None,
    governor: BudgetGovernor | None = None,
    clock: Clock | None = None,
) -> DiscoveredNewsItem:
    """Summarize one discovered news article using quarantined A17 NewsSummarizerAgent."""
    clk = clock or SystemClock()
    now = clk.now()
    limits = PROFILES["lightweight"]
    gov = governor or BudgetGovernor(limits, name=f"sum-{item.article_id}", clock=clk)
    ctx = AgentContext(
        router=router,
        prompts=prompts or default_prompt_registry(),
        governor=gov,
        clock=clk,
    )
    inv_id = uuid7()
    task = AgentTask(
        task_id=uuid7(),
        investigation_id=inv_id,
        agent_id="A17",
        agent_version=NewsSummarizerAgent.agent_version,
        prompt_version="summarize_article@1",
        objective="summarize discovered news article",
        budget=BudgetSlice(
            max_llm_calls=limits.max_llm_calls,
            max_tokens=limits.max_tokens,
            max_tool_calls=0,
            deadline=now,
            max_depth=limits.max_depth,
        ),
        idempotency_key=node_idempotency_key(
            inv_id, "A17", str(item.article_id), NewsSummarizerAgent.agent_version, "v1"
        ),
        created_at=now,
    )
    outcome = await NewsSummarizerAgent().execute(
        task,
        SummarizeInput(
            article_id=item.article_id,
            title=item.title,
            url=item.url,
            author=item.author,
            published_at=item.published_at,
            article_text=item.full_text,
            max_points=max_points,
            deterministic_only=deterministic_only,
        ),
        ctx,
    )
    if outcome.output is None:
        return item
    return item.model_copy(
        update={
            "summary": outcome.output.summary,
            "key_points": outcome.output.key_points,
            "author": item.author or outcome.output.detected_author,
        }
    )


def _fallback_claims_from_item(item: DiscoveredNewsItem, *, max_claims: int = 3) -> list[Claim]:
    claims: list[Claim] = []
    for start, end in sentence_spans(item.full_text):
        snippet = " ".join(item.full_text[start:end].split())
        if not 20 <= len(snippet) <= 600:
            continue
        claims.append(
            Claim(
                claim_id=uuid7(),
                article_id=item.article_id,
                text=snippet,
                original_span=(start, end),
                claim_type=ClaimType.EVENT,
                check_worthiness=0.75,
                verifiable=True,
                impact=Impact.MEDIUM,
            )
        )
        if len(claims) >= max_claims:
            break
    return claims


def _candidate_passages(claim: Claim, text: str) -> list[PassageRef]:
    """The sentences of ``text`` that share the most words with the claim."""
    scored: list[tuple[float, int, int]] = []
    for start, end in sentence_spans(text):
        if not 20 <= end - start <= 600:
            continue
        score = relevance(text[start:end], claim.text)
        if score >= MIN_PASSAGE_RELEVANCE:
            scored.append((score, start, end))
    scored.sort(key=lambda row: (-row[0], row[1]))
    return [PassageRef(start=s, end=e) for _, s, e in scored[:PASSAGES_PER_SOURCE]]


async def _judge_source(
    claim: Claim,
    item: DiscoveredNewsItem,
    snapshot: Snapshot,
    passages: list[PassageRef],
    ctx: AgentContext,
    *,
    investigation_id: UUID,
    limits: BudgetLimits,
    now: datetime,
) -> list[Evidence] | str:
    """What one other article says about a claim (A05), or why it could not be checked."""
    task = AgentTask(
        task_id=uuid7(),
        investigation_id=investigation_id,
        agent_id="A05",
        agent_version=EvidenceAnalystAgent.agent_version,
        prompt_version="default",
        objective="check a claim against another selected article",
        budget=BudgetSlice(
            max_llm_calls=limits.max_llm_calls,
            max_tokens=limits.max_tokens,
            max_tool_calls=0,
            deadline=now,
            max_depth=limits.max_depth,
        ),
        idempotency_key=node_idempotency_key(
            investigation_id,
            "A05",
            f"{claim.claim_id}:{item.article_id}",
            EvidenceAnalystAgent.agent_version,
            "default",
        ),
        created_at=now,
    )
    outcome = await EvidenceAnalystAgent().execute(
        task,
        EvidenceAnalysisInput(
            claim=claim,
            snapshot=snapshot,
            text=item.full_text,
            passages=passages,
            source_id=uuid7(),
            publisher=item.publisher,
            source_type=classify_source(item.publisher),
            article_id=item.article_id,
        ),
        ctx,
    )
    if outcome.output is None:
        error = outcome.result.error
        return f"{error.code.value}: {error.message[:200]}" if error else "no result"
    if not outcome.output.evidence and outcome.output.counts.get("model_output_invalid"):
        return "model_output_invalid"  # an unreadable reply is not "read and found nothing"
    return list(outcome.output.evidence)


async def _drop_duplicates(
    claims: list[Claim],
    ctx: AgentContext,
    *,
    topic: str,
    investigation_id: UUID,
    limits: BudgetLimits,
    now: datetime,
) -> tuple[set[UUID], list[str]]:
    """IDs of the claims to verify, and a note for each claim merged away (A19)."""
    task = AgentTask(
        task_id=uuid7(),
        investigation_id=investigation_id,
        agent_id="A19",
        agent_version=ClaimGrouperAgent.agent_version,
        prompt_version="group_claims@4",
        objective="merge claims that state the same fact",
        budget=BudgetSlice(
            max_llm_calls=limits.max_llm_calls,
            max_tokens=limits.max_tokens,
            max_tool_calls=0,
            deadline=now,
            max_depth=limits.max_depth,
        ),
        idempotency_key=node_idempotency_key(
            investigation_id, "A19", "claims", ClaimGrouperAgent.agent_version, "v4"
        ),
        created_at=now,
    )
    everything = {claim.claim_id for claim in claims}
    outcome = await ClaimGrouperAgent().execute(
        task, GroupInput(claims=claims[:40], topic=topic[:300]), ctx
    )
    if outcome.output is None:
        return everything, ["duplicate claims were not merged"]
    text = {claim.claim_id: claim.text for claim in claims}
    merged = outcome.output.merged_into
    notes = [f'merged duplicate "{text[a]}" into "{text[b]}"' for a, b in merged.items()]
    result = outcome.result
    off_topic = outcome.output.off_topic
    notes += [f'left out as off topic "{text[c]}"' for c in off_topic]
    return everything - merged.keys() - set(off_topic), [*result.warnings, *notes]


async def generate_and_polish_news(
    topic: str,
    selected_items: Sequence[DiscoveredNewsItem],
    router: ModelRouter,
    *,
    genre: Genre = "news",
    angle: str = "",
    words: int = 200,
    max_polish_rounds: int = 2,
    publish_requires_human: bool = True,
    deterministic_only: bool = False,
    prompts: PromptRegistry | None = None,
    governor: BudgetGovernor | None = None,
    clock: Clock | None = None,
    store: SqliteCaseStore | None = None,
) -> TopicNewsPackage:
    """Synthesize a verified, polished news article from user-selected discovered news."""
    if not selected_items:
        raise ValueError("select at least one discovered news item to generate an article")

    clk = clock or SystemClock()
    now = clk.now()
    inv_id = uuid7()
    # Longer pieces need more facts, so more claims are read from each source.
    # A cap on claims for the whole draft: every one of them still has to be checked.
    total_claims = 8 if words <= 100 else 12 if words <= 300 else 18 if words <= 600 else 24
    per_source = max(3, min(8, -(-total_claims * 3 // (2 * max(1, len(selected_items))))))
    max_passages = max(MAX_PASSAGES_PER_DRAFT, total_claims * 5)
    limits = PROFILES["breaking" if words <= 600 else "deep"]  # articles x claims x passages
    gov = governor or BudgetGovernor(limits, name=f"topic-{inv_id}", clock=clk)
    reg = prompts or default_prompt_registry()
    ctx = AgentContext(router=router, prompts=reg, governor=gov, clock=clk)

    # 1. Lineage over the selected news articles so copies/syndications count once.
    lineage = analyze_lineage(
        [
            SourceDocument(
                doc_id=item.snapshot_id,
                text=item.full_text,
                published_at=item.published_at,
                is_primary_record=classify_source(item.publisher).value == "primary_official",
            )
            for item in selected_items
        ]
    )

    # 2. Extract verifiable claims from each selected article (A03, quarantined, with fallback).
    ledger: list[LedgerEntry] = []
    policy = default_policy()
    warnings: list[str] = []
    can_compare = (
        not deterministic_only
        and router.has_role("evidence_stance")
        and router.has_role("evidence_context")
    )
    if len(selected_items) > 1 and not can_compare:
        warnings.append("articles were not checked against each other (no evidence model)")
    passages_used = 0
    drafted: list[tuple[DiscoveredNewsItem, Claim]] = []
    for item in selected_items:
        extracted: list[Claim] = []
        model_answered = False
        if not deterministic_only and router.has_role("claim_extract"):
            task = AgentTask(
                task_id=uuid7(),
                investigation_id=inv_id,
                agent_id="A03",
                agent_version=ClaimExtractorAgent.agent_version,
                prompt_version="default",
                objective=f"extract claims for topic {topic[:80]}",
                budget=BudgetSlice(
                    max_llm_calls=limits.max_llm_calls,
                    max_tokens=limits.max_tokens,
                    max_tool_calls=0,
                    deadline=now,
                    max_depth=limits.max_depth,
                ),
                idempotency_key=node_idempotency_key(
                    inv_id,
                    "A03",
                    str(item.article_id),
                    ClaimExtractorAgent.agent_version,
                    "default",
                ),
                created_at=now,
            )
            out = await ClaimExtractorAgent().execute(
                task,
                ClaimExtractionInput(
                    article_id=item.article_id,
                    article_text=item.full_text,
                    article_date=item.published_at or now,
                    source_url=item.url,
                    focus=f"{topic}. {angle}".strip()[:600],
                    max_claims=per_source,
                ),
                ctx,
            )
            if out.output is None:
                warnings.append(
                    f"claim extraction failed for {item.publisher}; used its first sentences"
                )
            else:
                model_answered = True
                extracted = [c for c in out.output.claims if c.verifiable][:per_source]

        # "The model found no claim" is an answer. Raw sentences are only a stand-in for
        # when there is no model reply at all; otherwise menus and code become "claims".
        if not extracted and model_answered:
            warnings.append(f"no checkable claim found in {item.publisher}")
        elif not extracted:
            extracted = _fallback_claims_from_item(item, max_claims=3)

        drafted.extend((item, claim) for claim in extracted)

    # 2b. One fact, one claim; adverts and unrelated items are left out.
    if len(drafted) > 1 and not deterministic_only and router.has_role(GROUP_ROLE):
        kept, notes = await _drop_duplicates(
            [claim for _, claim in drafted],
            ctx,
            topic=topic,
            investigation_id=inv_id,
            limits=limits,
            now=now,
        )
        drafted = [(item, claim) for item, claim in drafted if claim.claim_id in kept]
        warnings.extend(notes)

    # Take claims from each source in turn, so no single article fills the draft.
    seen_from: Counter[object] = Counter()
    ranked = []
    for position, (item, claim) in enumerate(drafted):
        ranked.append((seen_from[item.article_id], position, item, claim))
        seen_from[item.article_id] += 1
    drafted = [(item, claim) for _, _, item, claim in sorted(ranked, key=lambda r: r[:2])]
    drafted = drafted[:total_claims]

    for item, claim in drafted:
        group_id = lineage.group_of(item.snapshot_id)
        src_type = classify_source(item.publisher)
        start, end = claim.original_span
        excerpt = item.full_text[start:end]
        if not excerpt or len(excerpt) > 600:
            excerpt = excerpt[:600]
            end = start + len(excerpt)
        if not excerpt:
            continue
        ev = Evidence(
            evidence_id=uuid7(),
            claim_ids=[claim.claim_id],
            source_id=uuid7(),
            article_id=item.article_id,
            url=item.url,
            publisher=item.publisher,
            author=item.author,
            published_at=item.published_at,
            retrieved_at=now,
            snapshot_ref=item.snapshot_ref,
            snapshot_sha256=item.snapshot_sha256,
            excerpt=excerpt,
            excerpt_char_start=start,
            excerpt_char_end=end,
            evidence_type=src_type,
            directness=(
                Directness.PRIMARY
                if src_type.value == "primary_official"
                else Directness.DIRECT_SECONDARY
            ),
            stance=Stance.SUPPORTS,
            stance_confidence=ConfidenceMeta(kind="rule_derived"),
            origin_group_id=group_id,
            credibility_profile_id=None,
            extraction_method="llm_quarantined" if not deterministic_only else "rule",
            verification_status=VerificationStatus.QUOTE_VERIFIED,
        )
        evidence = [ev]
        # The claim's own article is one reporting origin. Corroboration or refutation can
        # only come from OTHER origins: copies of the same report are never re-counted.
        origins_read = {group_id}
        complete = True
        for other in selected_items:
            other_group = lineage.group_of(other.snapshot_id)
            if not can_compare or other_group == group_id or other.snapshot is None:
                continue
            passages = _candidate_passages(claim, other.full_text)
            if not passages:
                origins_read.add(other_group)
                continue
            if passages_used + len(passages) > max_passages:
                complete = False
                continue
            passages_used += len(passages)
            found = await _judge_source(
                claim,
                other,
                other.snapshot,
                passages,
                ctx,
                investigation_id=inv_id,
                limits=limits,
                now=now,
            )
            if isinstance(found, str):
                complete = False
                warnings.append(f"could not check a claim against {other.publisher} ({found})")
                continue
            origins_read.add(other_group)
            evidence.extend(e.model_copy(update={"origin_group_id": other_group}) for e in found)

        facts = ResearchFacts(
            origins_read=len(origins_read),
            complete=complete,
            circular_origin_ids=frozenset(lineage.circular_group_ids),
        )
        ver = build_verification(claim, evidence, facts, now=now, policy=policy)
        ledger.append(LedgerEntry(claim=claim, verification=ver, evidence=evidence))

    if not ledger:
        raise ValueError("selected articles produced no verifiable claims or quotes")

    supported_in_ledger = sum(
        1
        for entry in ledger
        if entry.verification.label.value
        in ("strongly_supported", "supported", "partially_supported")
    )
    unknowns = [f"Target length: {words} words"]
    if angle.strip():
        unknowns.append(f"Angle requested: {angle.strip()}")
    if supported_in_ledger == 0:
        unknowns.append(
            "No claim in this draft was corroborated by independent sources; each is "
            "attributed to the outlet that reported it."
        )

    # 3. Draft, verify citations (A14), audit neutrality (A13), polish via revisions, gate (A15).
    editorial = await run_editorial_pipeline(
        ledger,
        router,
        investigation_id=inv_id,
        genre=genre,
        min_supported_claims=1 if supported_in_ledger >= 1 else 0,
        publish_requires_human=publish_requires_human,
        max_revisions=max_polish_rounds,
        unknowns=unknowns,
        deterministic_only=deterministic_only,
        prompts=reg,
        governor=gov,
        clock=clk,
    )

    if store is not None:
        store.save_investigation_payload(
            investigation_id=inv_id,
            stage="completed",
            profile="standard",
            article_url=selected_items[0].url,
            article_date=now,
            checkpoint_json="{}",
            created_at=now,
            updated_at=now,
        )
        for entry in ledger:
            store.save_claim(entry.claim, investigation_id=inv_id)
            store.save_verification(entry.verification)
        if editorial.gate is not None:
            store.save_article(editorial.gate.article, investigation_id=inv_id)

    return TopicNewsPackage(
        topic=topic,
        selected_article_ids=[item.article_id for item in selected_items],
        ledger=ledger,
        editorial=editorial,
        warnings=list(dict.fromkeys([*warnings, *editorial.warnings])),
    )


def _save_pitch_packet(pitch: NewsPitch, article: GeneratedArticle, root: Path) -> Path:
    root.mkdir(parents=True, exist_ok=True)
    target = root / f"pitch-{article.article_id}-{pitch.publisher_id}.md"
    payload = render_pitch_markdown(pitch, article)
    fd, tmp_name = tempfile.mkstemp(dir=root, prefix=".pitch-")
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as handle:
            handle.write(payload)
        os.replace(tmp_name, target)
    except Exception:
        if os.path.exists(tmp_name):
            os.unlink(tmp_name)
        raise
    return target


async def pitch_news_to_publishers(
    article: GeneratedArticle,
    targets: Sequence[PublisherProfile],
    router: ModelRouter,
    *,
    editor_note: str = "",
    source_urls: Sequence[str] = (),
    pitch_dir: str | Path | None = None,
    port: PitchDeliveryPort | None = None,
    deliver: bool = False,
    deterministic_only: bool = False,
    prompts: PromptRegistry | None = None,
    governor: BudgetGovernor | None = None,
    clock: Clock | None = None,
    store: SqliteCaseStore | None = None,
) -> list[PitchDeliveryOutcome]:
    """Generate tailored pitches (A18) and save/deliver them safely to publishers."""
    if not targets:
        raise ValueError("at least one target publisher is required")
    clk = clock or SystemClock()
    now = clk.now()
    inv_id = uuid7()
    limits = PROFILES["lightweight"]
    gov = governor or BudgetGovernor(limits, name=f"pitch-{inv_id}", clock=clk)
    ctx = AgentContext(
        router=router,
        prompts=prompts or default_prompt_registry(),
        governor=gov,
        clock=clk,
    )
    task = AgentTask(
        task_id=uuid7(),
        investigation_id=inv_id,
        agent_id="A18",
        agent_version=PublisherPitchAgent.agent_version,
        prompt_version="pitch_news@1",
        objective="pitch verified article to publishers",
        budget=BudgetSlice(
            max_llm_calls=limits.max_llm_calls,
            max_tokens=limits.max_tokens,
            max_tool_calls=0,
            deadline=now,
            max_depth=limits.max_depth,
        ),
        idempotency_key=node_idempotency_key(
            inv_id, "A18", str(article.article_id), PublisherPitchAgent.agent_version, "v1"
        ),
        created_at=now,
    )
    out = await PublisherPitchAgent().execute(
        task,
        PitchInput(
            article=article,
            targets=list(targets),
            editor_note=editor_note,
            source_urls=list(source_urls),
            deterministic_only=deterministic_only,
        ),
        ctx,
    )
    if out.output is None:
        raise RuntimeError("PublisherPitchAgent produced no output")

    target_by_id = {t.publisher_id: t for t in targets}
    outcomes: list[PitchDeliveryOutcome] = []
    root = Path(pitch_dir) if pitch_dir is not None else None

    for pitch in out.output.pitches:
        target = target_by_id[pitch.publisher_id]
        saved_path = str(_save_pitch_packet(pitch, article, root)) if root is not None else None
        status: Literal["packet_saved", "delivered", "blocked", "failed"] = "packet_saved"
        detail = "pitch packet saved locally"

        if deliver and port is not None:
            dest_url = target.webhook_url or target.portal_url
            if not dest_url:
                status = "blocked"
                detail = "target has no webhook_url or portal_url"
            else:
                try:
                    validate_url(dest_url)
                except UrlBlocked as exc:
                    status = "blocked"
                    detail = f"SSRF guard blocked {dest_url}: {exc.reason}"
                else:
                    try:
                        detail = await port.send(target, pitch, article)
                        status = "delivered"
                    except Exception as exc:
                        status = "failed"
                        detail = f"delivery failed: {type(exc).__name__}"

        if store is not None:
            store.append_audit(
                actor_kind="agent",
                actor_id="A18",
                action=f"pitch:{status}",
                object_type="generated_article",
                object_id=f"{article.article_id}:v{article.version}",
                details={"publisher_id": target.publisher_id, "detail": detail},
            )
        outcomes.append(
            PitchDeliveryOutcome(
                pitch=pitch,
                status=status,
                packet_path=saved_path,
                detail=detail,
            )
        )

    return outcomes
