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
from dataclasses import dataclass, replace
from typing import TypeVar
from uuid import NAMESPACE_URL, UUID, uuid5

from meridian.agents.a04_reader import PassageReaderAgent, ReaderInput
from meridian.agents.a04_research.ports import (
    FetchFailed,
    FetchPort,
    SearchFailed,
    SearchItem,
    SearchPort,
)
from meridian.agents.a04_research.queries import (
    answered_questions,
    build_challenge_queries,
    build_queries,
)
from meridian.agents.a04_research.schemas import (
    DocumentRecord,
    DocumentStatus,
    DomainSummary,
    OriginSummary,
    QueryRecord,
    ResearchInput,
    ResearchOutput,
    StopReason,
)
from meridian.agents.a04_research.selection import (
    classify_source,
    domain_of,
    off_topic,
    select_urls,
)
from meridian.agents.a05_evidence_analyst import (
    EvidenceAnalysisInput,
    EvidenceAnalystAgent,
    PassageRef,
)
from meridian.agents.a05_evidence_analyst.guards import is_speech_claim
from meridian.agents.base import AgentContext, AgentOutput, BaseAgent
from meridian.core import BudgetError, DeadlineExceeded, KillSwitchEngaged
from meridian.core.budget import Resource
from meridian.evidence import LineageResult, SourceDocument, analyze_lineage
from meridian.evidence.attribution import (
    cited_outlets,
    outlet_of_domain,
    paragraph_of,
    shared_speaker,
)
from meridian.models import RouterError
from meridian.schemas import Evidence, FailureCode, SourceType, Stance, Usage

T = TypeVar("T")
MAX_DETAIL = 300
CANDIDATE_POOL_FACTOR = 3  # candidates considered per wanted page (replacements for failures)
READ_STATUSES = frozenset({"analyzed", "no_passages", "no_evidence", "model_failed"})
MAX_CONSECUTIVE_MODEL_FAILURES = 2
COMPLETE: tuple[StopReason, ...] = ("enough_origins", "max_pages", "queries_exhausted")
INPUT_DOC_ID = UUID(int=0)  # stands for the input article in the lineage analysis; never a page


class _Stop(Exception):  # noqa: N818 - control flow inside run()
    def __init__(self, reason: StopReason) -> None:
        self.reason = reason


class ResearchAgent(BaseAgent[ResearchInput, ResearchOutput]):
    agent_id = "A04"
    agent_version = "0.1.0"
    quarantined = False  # it has tools; it never reads page text with a model itself

    def __init__(
        self,
        search: SearchPort,
        fetch: FetchPort,
        challenge: Callable[[ResearchOutput], bool] | None = None,
    ) -> None:
        """``challenge`` sees the finished research and says whether to look for counter-evidence.

        It is code (the decision table), never a model. Without it there is no second round."""
        self._search = search
        self._fetch = fetch
        self._challenge = challenge

    async def run(self, inp: ResearchInput, ctx: AgentContext) -> AgentOutput[ResearchOutput]:
        state = _State(inp)
        main = _Phase(
            page_limit=inp.max_pages,
            fetch_limit=inp.fetch_limit(),
            enough=inp.min_decisive_origins,
            skip_domains=inp.skip_domains,
        )
        reason = await self._phase(
            build_queries(inp.claim.text, inp.max_rounds, plan=inp.plan), main, inp, ctx, state
        )
        if self._challenge and reason in COMPLETE and self._challenge(state.output(reason)):
            await self._challenge_round(inp, ctx, state)
        return state.finish(reason, ctx)

    async def _challenge_round(self, inp: ResearchInput, ctx: AgentContext, state: _State) -> None:
        """Same state, so copies are grouped across both rounds; only unused sites are read."""
        phase = _Phase(
            page_limit=state.reads() + inp.challenge_pages,
            fetch_limit=state.fetches + 4 * inp.challenge_pages,
            enough=None,  # read the whole allowance: the point is to keep looking
            skip_domains=[*inp.skip_domains, *state.domain_pages],
            challenge=True,
        )
        reads_before, evidence_before = state.reads(), len(state.evidence)
        queries = build_challenge_queries(
            inp.claim.text,
            inp.challenge_rounds,
            [q.query for q in state.queries],
            plan=inp.plan,
        )
        state.model_failures = 0
        state.challenge_stop = await self._phase(queries, phase, inp, ctx, state)
        state.challenge_pages_read = state.reads() - reads_before
        state.challenge_evidence_ids = [e.evidence_id for e in state.evidence[evidence_before:]]

    async def _phase(
        self,
        queries: list[str],
        phase: _Phase,
        inp: ResearchInput,
        ctx: AgentContext,
        state: _State,
    ) -> StopReason:
        try:
            for query in queries:
                if state.reads() >= phase.page_limit:
                    raise _Stop("max_pages")
                if state.fetches >= phase.fetch_limit:
                    raise _Stop("max_fetches")
                await self._round(len(state.queries) + 1, query, phase, inp, ctx, state)
        except _Stop as stop:
            return stop.reason
        except KillSwitchEngaged:
            return "kill_switch"
        except DeadlineExceeded:
            return "deadline"
        except BudgetError:
            return "budget_exhausted"
        return "queries_exhausted"

    async def _tool(self, ctx: AgentContext, make_call: Callable[[], Awaitable[T]]) -> T:
        """Run one tool call under a tool-call reservation; a failed call still counts as spent."""
        reservation = ctx.governor.reserve(Resource.TOOL_CALLS)
        try:
            return await make_call()
        finally:
            if not reservation.done:
                reservation.commit()

    async def _round(
        self,
        number: int,
        query: str,
        phase: _Phase,
        inp: ResearchInput,
        ctx: AgentContext,
        state: _State,
    ) -> None:
        record = QueryRecord(round=number, query=query, challenge=phase.challenge)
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
        # Candidates beyond the pages wanted this round are replacements for pages that cannot be
        # fetched (robots.txt, 403, too large): only pages actually READ count toward the limits.
        pool = min(inp.pages_per_round * CANDIDATE_POOL_FACTOR, phase.fetch_limit - state.fetches)
        chosen, left_out = select_urls(
            items,
            seen_urls=state.seen_urls,
            domain_counts=state.domain_pages,
            max_per_domain=inp.max_per_domain,
            limit=max(pool, 0),
            skip_domains=phase.skip_domains,
            exclude_fact_check=inp.exclude_fact_check,
        )
        record.left_out = dict(left_out)
        read_before = state.reads()
        for item in chosen:
            if (
                state.reads() - read_before >= inp.pages_per_round
                or state.reads() >= phase.page_limit
            ):
                break
            if state.fetches >= phase.fetch_limit:
                raise _Stop("max_fetches")
            record.selected += 1
            await self._read(item, inp, ctx, state)
            if phase.enough is not None and state.decisive() >= phase.enough:
                raise _Stop("enough_origins")
            if state.model_failures >= MAX_CONSECUTIVE_MODEL_FAILURES:
                raise _Stop("model_unavailable")
        if state.reads() >= phase.page_limit:
            raise _Stop("max_pages")
        if state.fetches >= phase.fetch_limit:
            raise _Stop("max_fetches")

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
        if off_topic(inp.claim.text, text):
            record("off_topic", text_chars=len(text), **common)
            return
        state.lineage_docs[snapshot.snapshot_id] = SourceDocument(
            doc_id=snapshot.snapshot_id,
            text=text,
            published_at=snapshot.published_at,
            is_primary_record=classify_source(domain) is SourceType.PRIMARY_OFFICIAL,
        )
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
        for passage in judged.output.items:
            if passage.evidence:
                first = passage.model_stance.value if passage.model_stance else "unknown"
                state.judgements[str(passage.evidence.evidence_id)] = [
                    f"model: {first}",
                    *passage.notes,
                ]
        record(
            "analyzed" if found else "no_evidence",
            text_chars=len(text),
            passages=len(read.output.passages),
            evidence_ids=[e.evidence_id for e in found],
            **common,
        )


def _input_group(lineage: LineageResult | None) -> UUID | None:
    """The origin group that holds the input article, if one was given."""
    return lineage.doc_to_group.get(INPUT_DOC_ID) if lineage else None


def _shared(labels: list[set[str]]) -> list[str]:
    """The named sources that two or more pages of one origin rest on."""
    counts = Counter(label for page in labels for label in page)
    return sorted(label for label, n in counts.items() if n > 1)


@dataclass(frozen=True)
class _Phase:
    page_limit: int  # total pages read (both rounds) at which this round ends
    fetch_limit: int
    enough: int | None  # decisive origins that end the round early
    skip_domains: list[str]
    challenge: bool = False


class _State:
    def __init__(self, inp: ResearchInput) -> None:
        self.inp = inp
        self.documents: list[DocumentRecord] = []
        self.queries: list[QueryRecord] = []
        self.evidence: list[Evidence] = []
        self.judgements: dict[str, list[str]] = {}
        self.seen_urls: set[str] = set()
        self.domain_pages: Counter[str] = Counter()
        self.sources: dict[str, UUID] = {}
        self.warnings: list[str] = []
        self.usage = Usage()
        self.searches = 0
        self.fetches = 0
        self.model_failures = 0
        self.lineage_docs: dict[UUID, SourceDocument] = {}
        self.challenge_pages_read = 0
        self.challenge_evidence_ids: list[UUID] = []
        self.challenge_stop: StopReason | None = None

    def reads(self) -> int:
        """Pages fetched AND given to the reader (failures and thin pages do not count)."""
        return sum(1 for d in self.documents if d.status in READ_STATUSES)

    def source_id(self, domain: str, ctx: AgentContext) -> UUID:
        if domain not in self.sources:
            self.sources[domain] = ctx.new_id()
        return self.sources[domain]

    def _domain_stances(self) -> dict[str, Counter[Stance]]:
        by_id = {e.evidence_id: e for e in self.evidence}
        result: dict[str, Counter[Stance]] = {}
        for doc in self.documents:
            if doc.status not in READ_STATUSES:
                continue
            counter = result.setdefault(doc.domain, Counter())
            for evidence_id in doc.evidence_ids:
                counter[by_id[evidence_id].stance] += 1
        return result

    def _origins(self) -> tuple[LineageResult | None, dict[UUID, Counter[Stance]]]:
        """Origin groups of the pages read, and the stances found in each group."""
        if not self.lineage_docs:
            return None, {}
        documents = list(self.lineage_docs.values())
        if self.inp.link_attribution:
            documents = self._with_attribution(documents)
        if self.inp.input_text:
            documents.append(SourceDocument(doc_id=INPUT_DOC_ID, text=self.inp.input_text))
        lineage = analyze_lineage(documents)
        by_id = {e.evidence_id: e for e in self.evidence}
        counts: dict[UUID, Counter[Stance]] = {}
        for doc in self.documents:
            if doc.snapshot_id is None or doc.snapshot_id not in lineage.doc_to_group:
                continue
            counter = counts.setdefault(lineage.group_of(doc.snapshot_id), Counter())
            for evidence_id in doc.evidence_ids:
                counter[by_id[evidence_id].stance] += 1
        return lineage, counts

    def _rests_on(self) -> dict[UUID, set[str]]:
        """For each page: the outlets it cites and, if all its decisive quotes are one person's
        statement, that person. A claim that somebody SAID something is not linked by speaker:
        there the pages are witnesses of the saying, not repeaters of its content."""
        by_id = {e.evidence_id: e for e in self.evidence}
        by_speaker = not is_speech_claim(self.inp.claim.text)
        result: dict[UUID, set[str]] = {}
        for doc in self.documents:
            if doc.snapshot_id not in self.lineage_docs:
                continue
            text = self.lineage_docs[doc.snapshot_id].text
            quotes = [
                by_id[i].excerpt
                for i in doc.evidence_ids
                if by_id[i].stance in (Stance.SUPPORTS, Stance.REFUTES)
            ]
            own = outlet_of_domain(doc.domain)
            found = cited_outlets(text, [paragraph_of(text, q) for q in quotes])
            labels = {f"cites {o}" for o in found if o != own}
            if own:
                labels.add(f"cites {own}")  # the outlet's own page belongs with those citing it
            speaker = shared_speaker(quotes) if by_speaker else None
            if speaker:
                labels.add(f"statement by {speaker}")
            result[doc.snapshot_id] = labels
        return result

    def _with_attribution(self, documents: list[SourceDocument]) -> list[SourceDocument]:
        """Pages resting on the same source all cite one stand-in node, which joins them."""
        rests_on = self._rests_on()
        nodes: dict[str, UUID] = {}
        linked = []
        for document in documents:
            labels = rests_on.get(document.doc_id, set())
            ids = {nodes.setdefault(label, uuid5(NAMESPACE_URL, label)) for label in labels}
            linked.append(replace(document, cites=frozenset(ids)))
        return linked + [SourceDocument(doc_id=i, text="") for i in nodes.values()]

    def decisive(self) -> int:
        """Independent origins (not sites) with at least one supporting or refuting passage.

        Origins that reuse the input article are left out: an article cannot confirm itself."""
        lineage, counts = self._origins()
        own = _input_group(lineage)
        return sum(
            1
            for group_id, c in counts.items()
            if group_id != own and (c[Stance.SUPPORTS] or c[Stance.REFUTES])
        )

    def _origin_summaries(
        self, lineage: LineageResult | None, counts: dict[UUID, Counter[Stance]]
    ) -> tuple[list[OriginSummary], list[Evidence]]:
        """One summary per origin group, and the evidence with its ``origin_group_id`` filled in."""
        if lineage is None:
            return [], list(self.evidence)
        doc_of = {
            ev_id: doc for doc in self.documents for ev_id in doc.evidence_ids if doc.snapshot_id
        }
        evidence = [
            e.model_copy(
                update={"origin_group_id": lineage.group_of(doc_of[e.evidence_id].snapshot_id)}  # type: ignore[arg-type]
            )
            for e in self.evidence
        ]
        url_of = {d.snapshot_id: d for d in self.documents if d.snapshot_id}
        origins: list[OriginSummary] = []
        own = _input_group(lineage)
        rests_on = self._rests_on() if self.inp.link_attribution else {}
        for group in lineage.groups:
            docs = [url_of[i] for i in group.doc_ids if i in url_of]
            if not docs:  # the input article alone: it is not something that was read
                continue
            tally = counts.get(group.group_id, Counter())
            root = url_of.get(group.root_doc_id)
            origins.append(
                OriginSummary(
                    group_id=group.group_id,
                    domains=sorted({d.domain for d in docs}),
                    urls=[d.url for d in docs],
                    root_url=root.url if root else None,
                    supports=tally[Stance.SUPPORTS],
                    refutes=tally[Stance.REFUTES],
                    context=tally[Stance.CONTEXT],
                    circular=group.circular_sourcing,
                    linked_by=_shared(
                        [rests_on.get(i, set()) for i in group.doc_ids if i in url_of]
                    ),
                    copy_of_input=group.group_id == own,
                )
            )
        return origins, evidence

    def output(self, reason: StopReason) -> ResearchOutput:
        """What has been found so far (no side effects)."""
        stances = self._domain_stances()
        pages = Counter(d.domain for d in self.documents if d.status in READ_STATUSES)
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
        lineage, counts = self._origins()
        origins, evidence = self._origin_summaries(lineage, counts)
        independent = [o for o in origins if not o.copy_of_input]
        copy_groups = {o.group_id for o in origins if o.copy_of_input}
        independent_evidence = [e for e in evidence if e.origin_group_id not in copy_groups]
        if self.inp.plan is not None:
            answered_ids, seen_types = answered_questions(self.inp.plan, independent_evidence)
        else:
            answered_ids = []
            seen_types = {
                e.evidence_type
                for e in independent_evidence
                if e.stance in (Stance.SUPPORTS, Stance.REFUTES)
            }
        return ResearchOutput(
            evidence=evidence,
            documents=self.documents,
            queries=self.queries,
            domains=domains,
            origins=origins,
            stop_reason=reason,
            searches=self.searches,
            fetches=self.fetches,
            supporting_domains=supporting,
            refuting_domains=refuting,
            decisive_domains=decisive,
            supporting_origins=sum(1 for o in independent if o.supports),
            refuting_origins=sum(1 for o in independent if o.refutes),
            decisive_origins=sum(1 for o in independent if o.supports or o.refutes),
            judgements=self.judgements,
            challenge_pages_read=self.challenge_pages_read,
            challenge_evidence_ids=self.challenge_evidence_ids,
            challenge_stop=self.challenge_stop,
            answered_question_ids=answered_ids,
            seen_source_types=sorted(seen_types, key=lambda t: t.value),
        )

    def finish(self, reason: StopReason, ctx: AgentContext) -> AgentOutput[ResearchOutput]:
        output = self.output(reason)
        if any(o.copy_of_input for o in output.origins):
            self.warnings.append("page(s) that reuse the input article were not counted")
        if self.challenge_stop and self.challenge_stop not in COMPLETE:
            self.warnings.append(f"the refutation search stopped early: {self.challenge_stop}")
        usage = self.usage.plus(Usage(tool_calls=self.searches + self.fetches))
        complete = reason in COMPLETE
        if not complete:
            self.warnings.append(f"the research stopped early: {reason}")
        return AgentOutput(
            output=output,
            usage=usage,
            summary=(
                f"{len(self.evidence)} evidence item(s) from {self.reads()} page(s) read on "
                f"{len({d.domain for d in self.documents if d.status in READ_STATUSES})} site(s) "
                f"and {len(output.origins)} origin(s); "
                f"{output.decisive_origins} origin(s) support or refute; stopped: {reason}."
            ),
            warnings=self.warnings,
            status="ok" if complete else "partial",
            output_refs={"evidence_ids": [e.evidence_id for e in output.evidence]},
        )
