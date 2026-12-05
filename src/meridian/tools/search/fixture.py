"""Record and replay of search responses (offline development, tests and benchmark caches).

``RecordingProvider`` wraps a real provider and appends every response to a JSON Lines file, with
the capture date, so a run can be reproduced later (EVALUATION_AND_BENCHMARKING section 1.6).
``FixtureProvider`` replays such a file. A replay for a query that was never recorded is an error,
never an invented answer.
"""

from __future__ import annotations

import hashlib
import json
from datetime import datetime
from pathlib import Path

from pydantic import ValidationError

from meridian.core.clock import Clock, SystemClock
from meridian.tools.search.errors import BAD_RESPONSE, FIXTURE_MISS, SearchError
from meridian.tools.search.provider import SearchProvider
from meridian.tools.search.types import SearchQuery, SearchResponse


def query_key(query: SearchQuery) -> str:
    """Stable identity of a query (text is compared case- and whitespace-insensitively)."""
    payload = query.model_dump(mode="json")
    payload["text"] = " ".join(query.text.lower().split())
    return hashlib.sha256(json.dumps(payload, sort_keys=True).encode("utf-8")).hexdigest()


class RecordingProvider:
    def __init__(self, inner: SearchProvider, path: str | Path, clock: Clock | None = None) -> None:
        self.name = inner.name
        self._inner = inner
        self._path = Path(path)
        self._clock = clock or SystemClock()

    async def search(self, query: SearchQuery) -> SearchResponse:
        response = await self._inner.search(query)
        record = {
            "captured_at": self._clock.now().isoformat(),
            "provider": self._inner.name,
            "key": query_key(query),
            "response": response.model_dump(mode="json"),
        }
        self._path.parent.mkdir(parents=True, exist_ok=True)
        with self._path.open("a", encoding="utf-8") as handle:
            handle.write(json.dumps(record, ensure_ascii=False, sort_keys=True) + "\n")
        return response


class FixtureProvider:
    name = "fixture"

    def __init__(self, path: str | Path) -> None:
        self._records: dict[str, SearchResponse] = {}
        self.captured_at: dict[str, datetime] = {}
        file = Path(path)
        try:
            lines = file.read_text(encoding="utf-8").splitlines()
        except OSError as exc:
            raise SearchError(FIXTURE_MISS, f"cannot read fixture file {file}: {exc}") from exc
        for number, line in enumerate(lines, 1):
            if not line.strip():
                continue
            try:
                record = json.loads(line)
                self._records[record["key"]] = SearchResponse.model_validate(record["response"])
                self.captured_at[record["key"]] = datetime.fromisoformat(record["captured_at"])
            except (ValueError, KeyError, TypeError, ValidationError) as exc:
                raise SearchError(
                    BAD_RESPONSE, f"{file}:{number}: unusable fixture record"
                ) from exc

    async def search(self, query: SearchQuery) -> SearchResponse:
        key = query_key(query)
        if key not in self._records:
            raise SearchError(
                FIXTURE_MISS, f"no recorded response for query {query.text!r} with these options"
            )
        return self._records[key]
