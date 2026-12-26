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
from meridian.agents.a04_research.source_tiers import (
    DEFAULT_SOURCES_CONFIG,
    TIER_LABELS,
    SourceTier,
    SourceTierConfig,
    classify_source_tier,
    default_source_tiers,
    load_source_tiers,
)

__all__ = [
    "DEFAULT_SKIP_DOMAINS",
    "DEFAULT_SOURCES_CONFIG",
    "FACT_CHECK_DOMAINS",
    "TIER_LABELS",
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
    "SourceTier",
    "SourceTierConfig",
    "build_queries",
    "classify_source",
    "classify_source_tier",
    "default_source_tiers",
    "domain_of",
    "keywords",
    "load_source_tiers",
    "select_urls",
]
