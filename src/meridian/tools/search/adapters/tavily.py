"""Tavily adapter (hosted search API with a free monthly credit allowance).

Request side, as documented by Tavily (docs.tavily.com, read 2026-12-08): ``POST /search`` with
``Authorization: Bearer <key>`` and a JSON body ``query``, ``max_results`` (at most 20),
``search_depth`` (``basic`` = 1 credit, ``advanced`` = 2 credits), ``topic``, ``time_range``,
``end_date`` (YYYY-MM-DD), ``include_published_date`` and the ``include_*`` switches. Response side
(documented, and as read by third-party clients; NOT yet confirmed against a live capture by this
project): ``results[]`` with ``title``, ``url``, ``content`` (a snippet), ``score`` and, when
requested, ``published_date`` (a best estimate that may be null).

Security and cost notes:
* The API key goes only into the ``Authorization`` header. It never appears in errors, warnings,
  ``repr`` or logs, and it is read from an environment variable by ``build_provider``.
* Like every adapter this requests nothing but ``{tavily_base_url}/search``; redirects are never
  followed, result URLs are never fetched here (only the Fetch Gateway fetches pages), proxies from
  the environment are ignored.
* Tavily snippets are untrusted text like any search result: cleaned by ``process_hits``.
* Every call costs credits (the free plan has 1,000 a month; the account's own dashboard is the
  authority). This adapter does not count credits; the caller's budget governor limits tool calls.
* Tavily has no result pages: ``page`` other than 1 is refused instead of silently repeating page 1.
"""

from __future__ import annotations

import json

import httpx

from meridian.core.clock import Clock, SystemClock
from meridian.tools.fetch_gateway.pacer import Pacer
from meridian.tools.search.config import SearchConfig
from meridian.tools.search.errors import (
    AUTH,
    BAD_QUERY,
    BAD_RESPONSE,
    QUOTA,
    RATE_LIMITED,
    TIMEOUT,
    UNAVAILABLE,
    SearchError,
)
from meridian.tools.search.process import RawHit, parse_published, process_hits
from meridian.tools.search.text import sanitize_query
from meridian.tools.search.types import SearchQuery, SearchResponse

TAVILY_MAX_RESULTS = 20
# Tavily documents 432 and 433 as plan-limit and pay-as-you-go-limit errors; that is taken from its
# documentation and NOT confirmed by a live call here.
_QUOTA_STATUSES = (402, 432, 433)


def _retry_after(value: str | None) -> float | None:
    try:
        seconds = float(value.strip()) if value else None
    except ValueError:
        return None
    return seconds if seconds is not None and seconds >= 0 else None


def _date_report(raw_hits: list[RawHit]) -> list[str]:
    """Say what Tavily gave for dates: missing, unreadable (with a sample) or fine."""
    if not raw_hits:
        return []
    missing = sum(1 for h in raw_hits if h.published in (None, ""))
    unreadable = [
        h.published
        for h in raw_hits
        if h.published not in (None, "") and parse_published(h.published) is None
    ]
    notes: list[str] = []
    if missing:
        notes.append(
            f"{missing} of {len(raw_hits)} results had no published_date from Tavily "
            "(only topic 'news' returns dates, and not for every page)"
        )
    if unreadable:
        sample = str(unreadable[0])[:60]
        notes.append(
            f"{len(unreadable)} published_date value(s) could not be read, for example {sample!r}"
        )
    return notes


class TavilyProvider:
    name = "tavily"

    def __init__(
        self,
        config: SearchConfig,
        *,
        api_key: str,
        transport: httpx.AsyncBaseTransport | None = None,
        clock: Clock | None = None,
        pacer: Pacer | None = None,
    ) -> None:
        if not api_key.strip() or any(ord(c) < 33 or ord(c) > 126 for c in api_key):
            raise SearchError(AUTH, "the Tavily API key is empty or contains invalid characters")
        self._config = config
        self._api_key = api_key.strip()
        self._clock = clock or SystemClock()
        self._pacer = pacer or Pacer()
        self._client = httpx.AsyncClient(
            transport=transport,
            follow_redirects=False,
            trust_env=False,
            timeout=httpx.Timeout(config.timeout_s),
        )

    def __repr__(self) -> str:
        return f"TavilyProvider(base_url={self._config.tavily_base_url!r}, api_key=<hidden>)"

    async def aclose(self) -> None:
        await self._client.aclose()

    async def __aenter__(self) -> TavilyProvider:
        return self

    async def __aexit__(self, *exc_info: object) -> None:
        await self.aclose()

    def _body(self, query: SearchQuery, text: str) -> dict[str, object]:
        body: dict[str, object] = {
            "query": text,
            "max_results": min(
                TAVILY_MAX_RESULTS, max(query.max_results, self._config.tavily_max_results)
            ),
            "search_depth": self._config.tavily_depth,
            "topic": self._config.tavily_topic,
            "include_answer": False,
            "include_raw_content": False,
            "include_images": False,
            "include_published_date": True,
        }
        if query.time_range:
            body["time_range"] = query.time_range
        if query.date_to is not None:
            body["end_date"] = query.date_to.isoformat()
        return body

    async def search(self, query: SearchQuery) -> SearchResponse:
        if query.page != 1:
            raise SearchError(
                BAD_QUERY,
                "Tavily has no result pages; use max_results (up to 20) instead of page",
            )
        text = sanitize_query(query.text)
        if not text:
            raise SearchError(BAD_QUERY, "query is empty after cleaning")
        await self._pacer.wait(self._config.tavily_base_url, self._config.min_interval_s)
        payload = await self._post(self._body(query, text))
        raw_hits, warnings = self._parse(payload)
        warnings.append(
            "the date_to cut-off was sent as end_date and is ALSO applied by Meridian using each "
            "result's published date (Tavily's dates are best estimates and may be missing)"
            if query.date_to is not None
            else ""
        )
        warnings.extend(_date_report(raw_hits))
        if query.language:
            warnings.append("Tavily does not support a language option; it was ignored")
        processed = process_hits(
            raw_hits, query.max_results, self._config.result_policy(query.date_to)
        )
        return SearchResponse(
            provider=self.name,
            query=query,
            hits=processed.hits,
            total_reported=None,
            retrieved_at=self._clock.now(),
            warnings=tuple(w for w in warnings if w) + processed.warnings,
            dropped=processed.dropped,
        )

    async def _post(self, body: dict[str, object]) -> object:
        url = f"{self._config.tavily_base_url}/search"
        headers = {
            "Accept": "application/json",
            "Authorization": f"Bearer {self._api_key}",
            "User-Agent": self._config.user_agent,
        }
        try:
            async with self._client.stream("POST", url, json=body, headers=headers) as response:
                self._check_status(response)
                content_type = response.headers.get("content-type", "").lower()
                if "json" not in content_type:
                    raise SearchError(
                        BAD_RESPONSE,
                        f"expected JSON but the server sent {content_type or 'no content type'}",
                    )
                data = bytearray()
                async for chunk in response.aiter_bytes():
                    data.extend(chunk)
                    if len(data) > self._config.max_response_bytes:
                        raise SearchError(
                            BAD_RESPONSE,
                            f"response larger than {self._config.max_response_bytes} bytes",
                        )
        except httpx.TimeoutException as exc:
            raise SearchError(
                TIMEOUT, f"search timed out ({type(exc).__name__})", retryable=True
            ) from exc
        except httpx.HTTPError as exc:
            raise SearchError(
                UNAVAILABLE,
                f"cannot reach the search server ({type(exc).__name__})",
                retryable=True,
            ) from exc
        try:
            return json.loads(bytes(data))
        except ValueError as exc:
            raise SearchError(BAD_RESPONSE, "response is not valid JSON") from exc

    @staticmethod
    def _check_status(response: httpx.Response) -> None:
        status = response.status_code
        if status == 200:
            return
        if status == 400:
            raise SearchError(BAD_QUERY, "HTTP 400: Tavily rejected the request parameters")
        if status in (401, 403):
            raise SearchError(
                AUTH, f"HTTP {status}: Tavily refused the API key (missing, wrong or disabled)"
            )
        if status == 429:
            raise SearchError(
                RATE_LIMITED,
                "HTTP 429: rate limited by Tavily",
                retryable=True,
                retry_after_s=_retry_after(response.headers.get("retry-after")),
            )
        if status in _QUOTA_STATUSES:
            raise SearchError(
                QUOTA,
                f"HTTP {status}: the plan's credit limit looks exhausted (free credits renew "
                "monthly; check the Tavily dashboard)",
            )
        if 300 <= status < 400:
            raise SearchError(
                BAD_RESPONSE,
                f"HTTP {status}: unexpected redirect; redirects are never followed",
            )
        if status >= 500:
            raise SearchError(UNAVAILABLE, f"HTTP {status} from Tavily", retryable=True)
        raise SearchError(BAD_RESPONSE, f"HTTP {status} from Tavily")

    @staticmethod
    def _parse(payload: object) -> tuple[list[RawHit], list[str]]:
        if not isinstance(payload, dict):
            raise SearchError(BAD_RESPONSE, "JSON response is not an object")
        results = payload.get("results")
        if not isinstance(results, list):
            raise SearchError(BAD_RESPONSE, "JSON response has no 'results' list")
        raw_hits: list[RawHit] = []
        malformed = 0
        for item in results:
            if not isinstance(item, dict):
                malformed += 1
                continue
            raw_hits.append(
                RawHit(
                    url=item.get("url"),
                    title=item.get("title"),
                    snippet=item.get("content"),
                    engines=("tavily",),
                    published=item.get("published_date"),
                    score=item.get("score"),
                )
            )
        warnings = [f"{malformed} malformed result entries were ignored"] if malformed else []
        return raw_hits, warnings
