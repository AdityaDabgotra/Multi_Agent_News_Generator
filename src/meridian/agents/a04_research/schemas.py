"""Input and output models of the research loop."""

from __future__ import annotations

from datetime import date, datetime
from typing import Literal
from uuid import UUID

from pydantic import Field

from meridian.agents.a02_planner.schemas import ClaimPlan
from meridian.agents.a04_research.selection import DEFAULT_SKIP_DOMAINS
from meridian.schemas import Claim, Evidence, MeridianModel, SourceType

StopReason = Literal[
    "enough_origins",
    "max_pages",
    "max_fetches",
    "queries_exhausted",
    "search_failed",
    "model_unavailable",
    "budget_exhausted",
    "deadline",
    "kill_switch",
]
DocumentStatus = Literal[
    "analyzed",
    "no_passages",
    "no_evidence",
    "fetch_failed",
    "too_little_text",
    "off_topic",
    "after_cutoff",
    "model_failed",
]


class ResearchInput(MeridianModel):
    claim: Claim
    max_rounds: int = Field(default=3, ge=1, le=5)  # one search query per round
    max_pages: int = Field(default=5, ge=1, le=30)  # pages fetched AND read in total
    # Fetch attempts, including pages that fail or are too thin (default: twice max_pages).
    max_fetch_attempts: int | None = Field(default=None, ge=1, le=60)
    pages_per_round: int = Field(default=3, ge=1, le=10)
    results_per_query: int = Field(default=10, ge=1, le=20)
    max_per_domain: int = Field(default=1, ge=1, le=3)
    # Stop when this many independent ORIGINS (not sites) support or refute the claim.
    min_decisive_origins: int = Field(default=3, ge=1, le=10)
    max_passages_per_page: int = Field(default=2, ge=1, le=5)
    min_text_chars: int = Field(default=400, ge=50, le=10_000)
    date_to: date | None = None  # leakage control: nothing published after this day is read
    skip_domains: list[str] = Field(default_factory=lambda: list(DEFAULT_SKIP_DOMAINS))
    exclude_fact_check: bool = False
    check_context: bool = True
    stance_prompt_version: int | None = Field(default=None, ge=1)
    # Text of the article the claim came from. A page that reuses it is NOT independent evidence.
    input_text: str | None = Field(default=None, min_length=1)
    # Count pages that rest on one named outlet or one person's statement as ONE origin (Step 8).
    link_attribution: bool = True
    # The refutation-seeking round (Step 7): extra budget, on sites not used before.
    challenge_rounds: int = Field(default=2, ge=1, le=4)
    challenge_pages: int = Field(default=3, ge=1, le=10)
    plan: ClaimPlan | None = None

    def fetch_limit(self) -> int:
        # many sites refuse automated readers, and a failed fetch costs no search credit
        return self.max_fetch_attempts or min(60, 4 * self.max_pages)


class QueryRecord(MeridianModel):
    round: int
    query: str
    results: int = 0
    selected: int = 0
    left_out: dict[str, int] = Field(default_factory=dict)
    error: str | None = None
    challenge: bool = False  # part of the refutation-seeking round


class DocumentRecord(MeridianModel):
    url: str
    domain: str
    status: DocumentStatus
    snapshot_id: UUID | None = None
    published_at: datetime | None = None
    text_chars: int = 0
    passages: int = 0
    evidence_ids: list[UUID] = Field(default_factory=list)
    detail: str | None = None


class DomainSummary(MeridianModel):
    domain: str
    pages: int = 0
    supports: int = 0
    refutes: int = 0
    context: int = 0


class OriginSummary(MeridianModel):
    """One origin group: pages that share a source (copies, reuse) count as ONE here."""

    group_id: UUID
    domains: list[str]
    urls: list[str]
    root_url: str | None = None  # the earliest or primary page of the group
    supports: int = 0
    refutes: int = 0
    context: int = 0
    circular: bool = False
    linked_by: list[str] = Field(default_factory=list)  # named sources its pages rest on
    copy_of_input: bool = False  # reuses the input article's text: never counted


class ResearchOutput(MeridianModel):
    evidence: list[Evidence] = Field(default_factory=list)
    documents: list[DocumentRecord] = Field(default_factory=list)
    queries: list[QueryRecord] = Field(default_factory=list)
    domains: list[DomainSummary] = Field(default_factory=list)
    origins: list[OriginSummary] = Field(default_factory=list)
    stop_reason: StopReason
    searches: int = 0
    fetches: int = 0
    supporting_domains: int = 0
    refuting_domains: int = 0
    decisive_domains: int = 0  # sites with at least one supporting or refuting passage
    supporting_origins: int = 0
    refuting_origins: int = 0
    decisive_origins: int = 0  # independent origins with a supporting or refuting passage
    # evidence id -> what the model first said and what the code checks changed
    judgements: dict[str, list[str]] = Field(default_factory=dict)
    challenge_pages_read: int = 0  # 0: the refutation-seeking round did not happen
    challenge_evidence_ids: list[UUID] = Field(default_factory=list)
    challenge_stop: StopReason | None = None
    answered_question_ids: list[str] = Field(default_factory=list)
    seen_source_types: list[SourceType] = Field(default_factory=list)
