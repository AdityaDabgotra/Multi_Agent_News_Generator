"""A04 research loop (privileged): queries, selection and the loop that uses the ports."""

from meridian.agents.a04_research.agent import ResearchAgent
from meridian.agents.a04_research.ports import (
    FetchedDocument,
    FetchFailed,
    FetchPort,
    PortFailure,
    SearchFailed,
    SearchItem,
    SearchPort,
)
from meridian.agents.a04_research.queries import build_queries, keywords
from meridian.agents.a04_research.schemas import (
    DocumentRecord,
    DomainSummary,
    OriginSummary,
    QueryRecord,
    ResearchInput,
    ResearchOutput,
)
from meridian.agents.a04_research.selection import (
    DEFAULT_SKIP_DOMAINS,
    FACT_CHECK_DOMAINS,
    classify_source,
    domain_of,
    select_urls,
)

__all__ = [
    "DEFAULT_SKIP_DOMAINS",
    "FACT_CHECK_DOMAINS",
    "DocumentRecord",
    "DomainSummary",
    "FetchFailed",
    "FetchPort",
    "FetchedDocument",
    "PortFailure",
    "OriginSummary",
    "QueryRecord",
    "ResearchAgent",
    "ResearchInput",
    "ResearchOutput",
    "SearchFailed",
    "SearchItem",
    "SearchPort",
    "build_queries",
    "classify_source",
    "domain_of",
    "keywords",
    "select_urls",
]
