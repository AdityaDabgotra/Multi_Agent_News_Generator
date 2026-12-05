"""SearXNG adapter (self-hosted metasearch; JSON API).

Request side (official docs, https://docs.searxng.org/dev/search_api.html): ``GET /search`` with
``q``, ``categories``, ``language``, ``pageno``, ``time_range`` (day, month or year only) and
``format=json``. The JSON format must be enabled in the instance's ``settings.yml``
(``search.formats``); otherwise the server answers 403.

Response side (as read by third-party clients; NOT yet confirmed against a live capture by this
project): top-level ``results`` (each with ``url``, ``title``, ``content``, ``engine`` and
optional ``engines``, ``publishedDate``, ``score``), optional ``number_of_results``,
``unresponsive_engines`` and ``error``. The parser tolerates missing or odd fields.

Security notes:
* The endpoint is the operator-configured ``base_url`` (often local), so it is NOT checked against
  the SSRF policy; result URLs ARE (``process_hits``). This adapter requests nothing but
  ``{base_url}/search``: no redirects are followed, no result URL is ever fetched here.
* The query is sanitised (``sanitize_query``) so claim text cannot use SearXNG bangs.
* Responses are size-capped and must be JSON.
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
    FORMAT_DISABLED,
    RATE_LIMITED,
    TIMEOUT,
    UNAVAILABLE,
    SearchError,
)
from meridian.tools.search.process import RawHit, process_hits
from meridian.tools.search.text import clean_text, sanitize_query
from meridian.tools.search.types import SearchQuery, SearchResponse

MAX_ENGINE_NAME = 40
MAX_WARNINGS = 5


def _retry_after(value: str | None) -> float | None:
    try:
        seconds = float(value.strip()) if value else None
    except ValueError:
        return None
    return seconds if seconds is not None and seconds >= 0 else None


class SearxngProvider:
    name = "searxng"

    def __init__(
        self,
        config: SearchConfig,
        *,
        transport: httpx.AsyncBaseTransport | None = None,
        clock: Clock | None = None,
        pacer: Pacer | None = None,
    ) -> None:
        self._config = config
        self._clock = clock or SystemClock()
        self._pacer = pacer or Pacer()
        self._client = httpx.AsyncClient(
            transport=transport,
            follow_redirects=False,
            trust_env=False,
            timeout=httpx.Timeout(config.timeout_s),
        )

    async def aclose(self) -> None:
        await self._client.aclose()

    async def __aenter__(self) -> SearxngProvider:
        return self

    async def __aexit__(self, *exc_info: object) -> None:
        await self.aclose()

    def _params(self, query: SearchQuery, text: str) -> dict[str, str]:
        params = {"q": text, "format": "json", "pageno": str(query.page)}
        if self._config.categories:
            params["categories"] = ",".join(self._config.categories)
        if self._config.engines:
            params["engines"] = ",".join(self._config.engines)
        if query.language:
            params["language"] = query.language
        if query.time_range:
            params["time_range"] = query.time_range
        return params

    async def search(self, query: SearchQuery) -> SearchResponse:
        text = sanitize_query(query.text)
        if not text:
            raise SearchError(BAD_QUERY, "query is empty after removing search-engine operators")
        await self._pacer.wait(self._config.base_url, self._config.min_interval_s)
        payload = await self._get(self._params(query, text))
        raw_hits, total, warnings = self._parse(payload)
        if query.date_to is not None:
            warnings.append(
                "SearXNG cannot limit results by end date; the date_to cut-off is applied "
                "by Meridian using each result's published date"
            )
        processed = process_hits(
            raw_hits, query.max_results, self._config.result_policy(query.date_to)
        )
        return SearchResponse(
            provider=self.name,
            query=query,
            hits=processed.hits,
            total_reported=total,
            retrieved_at=self._clock.now(),
            warnings=tuple(warnings) + processed.warnings,
            dropped=processed.dropped,
        )

    async def _get(self, params: dict[str, str]) -> object:
        url = f"{self._config.base_url}/search"
        headers = {"Accept": "application/json", "User-Agent": self._config.user_agent}
        try:
            async with self._client.stream("GET", url, params=params, headers=headers) as response:
                self._check_status(response)
                content_type = response.headers.get("content-type", "").lower()
                if "json" not in content_type:
                    raise SearchError(
                        BAD_RESPONSE,
                        f"expected JSON but the server sent {content_type or 'no content type'}; "
                        "is `search.formats` configured with json on the instance?",
                    )
                body = bytearray()
                async for chunk in response.aiter_bytes():
                    body.extend(chunk)
                    if len(body) > self._config.max_response_bytes:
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
            return json.loads(bytes(body))
        except ValueError as exc:
            raise SearchError(BAD_RESPONSE, "response is not valid JSON") from exc

    @staticmethod
    def _check_status(response: httpx.Response) -> None:
        status = response.status_code
        if status == 200:
            return
        if status == 403:
            raise SearchError(
                FORMAT_DISABLED,
                "HTTP 403: the instance refuses JSON output (enable `json` under `search.formats` "
                "in settings.yml) or blocks this client",
            )
        if status == 401:
            raise SearchError(AUTH, "HTTP 401: the search server requires authentication")
        if status == 429:
            raise SearchError(
                RATE_LIMITED,
                "HTTP 429: rate limited by the search server",
                retryable=True,
                retry_after_s=_retry_after(response.headers.get("retry-after")),
            )
        if 300 <= status < 400:
            raise SearchError(
                BAD_RESPONSE,
                f"HTTP {status}: unexpected redirect (check the base_url scheme and path); "
                "redirects are never followed",
            )
        if status >= 500:
            raise SearchError(UNAVAILABLE, f"HTTP {status} from the search server", retryable=True)
        raise SearchError(BAD_RESPONSE, f"HTTP {status} from the search server")

    @staticmethod
    def _parse(payload: object) -> tuple[list[RawHit], int | None, list[str]]:
        if not isinstance(payload, dict):
            raise SearchError(BAD_RESPONSE, "JSON response is not an object")
        error = payload.get("error")
        if isinstance(error, str) and error:
            raise SearchError(
                BAD_RESPONSE, f"search server reported an error: {clean_text(error, 200)}"
            )
        results = payload.get("results")
        if not isinstance(results, list):
            raise SearchError(BAD_RESPONSE, "JSON response has no 'results' list")
        warnings: list[str] = []
        raw_hits: list[RawHit] = []
        malformed = 0
        for item in results:
            if not isinstance(item, dict):
                malformed += 1
                continue
            engines: list[str] = []
            for value in [item.get("engine"), *(item.get("engines") or [])]:
                if isinstance(value, str) and value.strip():
                    engines.append(clean_text(value, MAX_ENGINE_NAME))
            raw_hits.append(
                RawHit(
                    url=item.get("url"),
                    title=item.get("title"),
                    snippet=item.get("content"),
                    engines=tuple(dict.fromkeys(engines)),
                    published=item.get("publishedDate"),
                    score=item.get("score"),
                )
            )
        if malformed:
            warnings.append(f"{malformed} malformed result entries were ignored")
        for entry in (payload.get("unresponsive_engines") or [])[:MAX_WARNINGS]:
            if isinstance(entry, list) and entry and isinstance(entry[0], str):
                reason = entry[1] if len(entry) > 1 and isinstance(entry[1], str) else "unknown"
                engine = clean_text(entry[0], MAX_ENGINE_NAME)
                warnings.append(f"engine {engine} unresponsive: {clean_text(reason, 80)}")
        total = payload.get("number_of_results")
        reported = (
            total if isinstance(total, int) and not isinstance(total, bool) and total >= 0 else None
        )
        return raw_hits, reported, warnings
