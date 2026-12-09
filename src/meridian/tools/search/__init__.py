"""Search tools: provider interface, SearXNG adapter, record/replay fixtures, result cleaning."""

import os
from collections.abc import Mapping

from meridian.tools.search.adapters.searxng import SearxngProvider
from meridian.tools.search.adapters.tavily import TavilyProvider
from meridian.tools.search.config import SearchConfig, load_search_config
from meridian.tools.search.errors import SearchError
from meridian.tools.search.fixture import FixtureProvider, RecordingProvider, query_key
from meridian.tools.search.process import (
    FACT_CHECK_DOMAINS,
    RawHit,
    ResultPolicy,
    parse_published,
    process_hits,
)
from meridian.tools.search.provider import SearchProvider
from meridian.tools.search.text import canonicalize_url, clean_text, dedupe_key, sanitize_query
from meridian.tools.search.types import SearchHit, SearchQuery, SearchResponse


def build_provider(config: SearchConfig, **kwargs: object) -> SearchProvider:
    """Create the provider named in ``config`` (``transport``/``clock``/``pacer`` are for tests).

    ``environ`` (default: the process environment) is where the Tavily API key is read from.
    """
    environ = kwargs.pop("environ", None)
    if config.provider == "fixture":
        if not config.fixture_path:
            raise SearchError("search_fixture_miss", "provider 'fixture' needs `fixture_path`")
        return FixtureProvider(config.fixture_path)
    if config.provider == "tavily":
        source: Mapping[str, str] = environ if isinstance(environ, Mapping) else os.environ
        key = source.get(config.tavily_api_key_env, "")
        if not key.strip():
            raise SearchError(
                "search_auth",
                f"environment variable {config.tavily_api_key_env} is not set "
                "(PowerShell: $env:TAVILY_API_KEY = 'tvly-...')",
            )
        return TavilyProvider(config, api_key=key, **kwargs)  # type: ignore[arg-type]
    return SearxngProvider(config, **kwargs)  # type: ignore[arg-type]


__all__ = [
    "FACT_CHECK_DOMAINS",
    "FixtureProvider",
    "RawHit",
    "RecordingProvider",
    "ResultPolicy",
    "SearchConfig",
    "SearchError",
    "SearchHit",
    "SearchProvider",
    "SearchQuery",
    "SearchResponse",
    "SearxngProvider",
    "TavilyProvider",
    "build_provider",
    "canonicalize_url",
    "clean_text",
    "dedupe_key",
    "load_search_config",
    "parse_published",
    "process_hits",
    "query_key",
    "sanitize_query",
]
