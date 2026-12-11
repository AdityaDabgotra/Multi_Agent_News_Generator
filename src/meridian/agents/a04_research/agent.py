"""A04 Research loop (the privileged half): search, fetch, read, analyze, stop.

Everything that decides what to do next is CODE: the queries (``queries.py``), which results to
open (``selection.py``), when to stop. Models only read page text, and only the quarantined
agents (the passage reader and A05) do that. Search titles and snippets are never shown to a
model. Sites are counted per host name; that is NOT independence (several sites may copy one
agency report): origin analysis comes later, so the counts here are called "domains".
"""

from __future__ import annotations

from collections import Counter
from collections.abc import Awaitable, Callable
from typing import TypeVar
from uuid import UUID

from meridian.agents.a04_reader import PassageReaderAgent, ReaderInput
from meridian.agents.a04_research.ports import (
    FetchFailed,
    FetchPort,
    SearchFailed,
    SearchItem,
    SearchPort,
)
from meridian.agents.a04_research.queries import build_queries
from meridian.agents.a04_research.schemas import (
    DocumentRecord,
    DocumentStatus,
    DomainSummary,
    QueryRecord,
    ResearchInput,
    ResearchOutput,
    StopReason,
)
from meridian.agents.a04_research.selection import classify_source, domain_of, select_urls
from meridian.agents.a05_evidence_analyst import (
    EvidenceAnalysisInput,
    EvidenceAnalystAgent,
    PassageRef,
)
from meridian.agents.base import AgentContext, AgentOutput, BaseAgent
from meridian.core import BudgetError, DeadlineExceeded, KillSwitchEngaged
from meridian.core.budget import Resource
from meridian.models import RouterError
from meridian.schemas import Evidence, FailureCode, Stance, Usage

T = TypeVar("T")
MAX_DETAIL = 300
MAX_CONSECUTIVE_MODEL_FAILURES = 2


class _Stop(Exception):  # noqa: N818 - control flow inside run()
    def __init__(self, reason: StopReason) -> None:
        self.reason = reason


class ResearchAgent(BaseAgent[ResearchInput, ResearchOutput]):
    agent_id = "A04"
    agent_version = "0.1.0"
    quarantined = False  # it has tools; it never reads page text with a model itself

    def __init__(self, search: SearchPort, fetch: FetchPort) -> None:
        self._search = search
        self._fetch = fetch

    async def run(self, inp: ResearchInput, ctx: AgentContext) -> AgentOutput[ResearchOutput]:
        state = _State(inp)
        reason: StopReason = "queries_exhausted"
        try:
            for number, query in enumerate(build_queries(inp.claim.text, inp.max_rounds), start=1):
                if len(state.documents) >= inp.max_pages:
                    raise _Stop("max_pages")
                await self._round(number, query, inp, ctx, state)
        except _Stop as stop:
            reason = stop.reason
        except KillSwitchEngaged:
            reason = "kill_switch"
        except DeadlineExceeded:
            reason = "deadline"
        except BudgetError:
            reason = "budget_exhausted"
        return state.finish(reason, ctx)

    async def _tool(self, ctx: AgentContext, make_call: Callable[[], Awaitable[T]]) -> T:
        """Run one tool call under a tool-call reservation; a failed call still counts as spent."""
        reservation = ctx.governor.reserve(Resource.TOOL_CALLS)
        try:
            return await make_call()
        finally:
            if not reservation.done:
                reservation.commit()

    async def _round(
        self, number: int, query: str, inp: ResearchInput, ctx: AgentContext, state: _State
    ) -> None:
        record = QueryRecord(round=number, query=query)
        state.queries.append(record)
        try:
            items = await self._tool(
                ctx,
                lambda: self._search.search(
                    query, max_results=inp.results_per_query, date_to=inp.date_to
                ),
            )
        except SearchFailed as exc:
            state.searches += 1
            record.error = f"{exc.code}: {exc.detail}"[:MAX_DETAIL]
            state.warnings.append(f"search {number} failed: {record.error}")
            if exc.retryable:
                return
            raise _Stop("search_failed") from exc
        state.searches += 1
        record.results = len(items)
        room = inp.max_pages - len(state.documents)
        chosen, left_out = select_urls(
            items,
            seen_urls=state.seen_urls,
            domain_counts=state.domain_pages,
            max_per_domain=inp.max_per_domain,
            limit=min(inp.pages_per_round, room),
            skip_domains=inp.skip_domains,
            exclude_fact_check=inp.exclude_fact_check,
        )
        record.selected = len(chosen)
        record.left_out = dict(left_out)
        for item in chosen:
            await self._read(item, inp, ctx, state)
            if state.decisive() >= inp.min_decisive_domains:
                raise _Stop("enough_domains")
            if state.model_failures >= MAX_CONSECUTIVE_MODEL_FAILURES:
                raise _Stop("model_unavailable")

    async def _read(
        self, item: SearchItem, inp: ResearchInput, ctx: AgentContext, state: _State
    ) -> None:
        domain = domain_of(item.url)
        state.seen_urls.add(item.url)
        state.domain_pages[domain] += 1

        def record(status: DocumentStatus, **extra: object) -> DocumentRecord:
            doc = DocumentRecord(url=item.url, domain=domain, status=status, **extra)
            state.documents.append(doc)
            return doc

        if item.published_at and inp.date_to and item.published_at.date() > inp.date_to:
            record("after_cutoff", published_at=item.published_at, detail="search result date")
            return
        try:
            document = await self._tool(ctx, lambda: self._fetch.fetch(item.url))
        except FetchFailed as exc:
            state.fetches += 1
            record("fetch_failed", detail=f"{exc.code}: {exc.detail}"[:MAX_DETAIL])
            return
        state.fetches += 1
        snapshot, text = document.snapshot, document.text
        common = {"snapshot_id": snapshot.snapshot_id, "published_at": snapshot.published_at}
        if snapshot.published_at and inp.date_to and snapshot.published_at.date() > inp.date_to:
            record("after_cutoff", text_chars=len(text), detail="page date", **common)
            return
        if len(text) < inp.min_text_chars:
            record("too_little_text", text_chars=len(text), **common)
            return
        try:
            read = await PassageReaderAgent().run(
                ReaderInput(
                    snapshot_id=snapshot.snapshot_id,
                    text_sha256=snapshot.text_sha256,
                    text=text,
                    source_url=snapshot.final_url,
                    question=inp.claim.text,
                    max_passages=inp.max_passages_per_page,
                ),
                ctx,
            )
            state.usage = state.usage.plus(read.usage)
            if not read.output.passages:
                state.model_failures = 0
                record("no_passages", text_chars=len(text), **common)
                return
            judged = await EvidenceAnalystAgent().run(
                EvidenceAnalysisInput(
                    claim=inp.claim,
                    snapshot=snapshot,
                    text=text,
                    passages=[PassageRef(start=p.start, end=p.end) for p in read.output.passages],
                    source_id=state.source_id(domain, ctx),
                    publisher=domain or "unknown",
                    source_type=classify_source(domain),
                    check_context=inp.check_context,
                    stance_prompt_version=inp.stance_prompt_version,
                ),
                ctx,
            )
        except RouterError as exc:
            if exc.code is FailureCode.BUDGET_EXHAUSTED:
                raise
            state.model_failures += 1
            record("model_failed", text_chars=len(text), detail=str(exc)[:MAX_DETAIL], **common)
            return
        state.model_failures = 0
        state.usage = state.usage.plus(judged.usage)
        found = judged.output.evidence
        state.evidence.extend(found)
        record(
            "analyzed" if found else "no_evidence",
            text_chars=len(text),
            passages=len(read.output.passages),
            evidence_ids=[e.evidence_id for e in found],
            **common,
        )


class _State:
    def __init__(self, inp: ResearchInput) -> None:
        self.inp = inp
        self.documents: list[DocumentRecord] = []
        self.queries: list[QueryRecord] = []
        self.evidence: list[Evidence] = []
        self.seen_urls: set[str] = set()
        self.domain_pages: Counter[str] = Counter()
        self.sources: dict[str, UUID] = {}
        self.warnings: list[str] = []
        self.usage = Usage()
        self.searches = 0
        self.fetches = 0
        self.model_failures = 0

    def source_id(self, domain: str, ctx: AgentContext) -> UUID:
        if domain not in self.sources:
            self.sources[domain] = ctx.new_id()
        return self.sources[domain]

    def _domain_stances(self) -> dict[str, Counter[Stance]]:
        by_id = {e.evidence_id: e for e in self.evidence}
        result: dict[str, Counter[Stance]] = {}
        for doc in self.documents:
            counter = result.setdefault(doc.domain, Counter())
            for evidence_id in doc.evidence_ids:
                counter[by_id[evidence_id].stance] += 1
        return result

    def decisive(self) -> int:
        stances = self._domain_stances()
        return sum(1 for c in stances.values() if c[Stance.SUPPORTS] or c[Stance.REFUTES])

    def finish(self, reason: StopReason, ctx: AgentContext) -> AgentOutput[ResearchOutput]:
        stances = self._domain_stances()
        pages = Counter(d.domain for d in self.documents)
        domains = [
            DomainSummary(
                domain=domain,
                pages=pages[domain],
                supports=c[Stance.SUPPORTS],
                refutes=c[Stance.REFUTES],
                context=c[Stance.CONTEXT],
            )
            for domain, c in stances.items()
        ]
        supporting = sum(1 for d in domains if d.supports)
        refuting = sum(1 for d in domains if d.refutes)
        decisive = sum(1 for d in domains if d.supports or d.refutes)
        output = ResearchOutput(
            evidence=self.evidence,
            documents=self.documents,
            queries=self.queries,
            domains=domains,
            stop_reason=reason,
            searches=self.searches,
            fetches=self.fetches,
            supporting_domains=supporting,
            refuting_domains=refuting,
            decisive_domains=decisive,
        )
        usage = self.usage.plus(Usage(tool_calls=self.searches + self.fetches))
        complete = reason in ("enough_domains", "max_pages", "queries_exhausted")
        if not complete:
            self.warnings.append(f"the research stopped early: {reason}")
        return AgentOutput(
            output=output,
            usage=usage,
            summary=(
                f"{len(self.evidence)} evidence item(s) from {len(self.documents)} page(s) on "
                f"{len(pages)} site(s); {decisive} site(s) support or refute; stopped: {reason}."
            ),
            warnings=self.warnings,
            status="ok" if complete else "partial",
            output_refs={"evidence_ids": [e.evidence_id for e in self.evidence]},
        )
