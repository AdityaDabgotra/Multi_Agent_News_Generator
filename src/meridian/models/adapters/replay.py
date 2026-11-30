"""Record/replay adapters so golden fixtures from a real model can be reused offline."""

from __future__ import annotations

import hashlib
import json
from pathlib import Path

from meridian.models.adapters.base import ModelAdapter
from meridian.models.errors import ProviderBadRequest
from meridian.models.types import CompletionRequest, RawCompletion


def request_fingerprint(request: CompletionRequest) -> str:
    """Stable hash of everything that determines a response (not the timeout)."""
    payload = {
        "model_id": request.model_id,
        "messages": [[m.role, m.content] for m in request.messages],
        "json_schema": request.json_schema,
        "temperature": request.temperature,
        "max_tokens": request.max_tokens,
    }
    blob = json.dumps(payload, sort_keys=True, ensure_ascii=False).encode("utf-8")
    return hashlib.sha256(blob).hexdigest()


class ReplayMiss(ProviderBadRequest):
    """No recorded response matches the request."""


class RecordingAdapter:
    """Wraps a real adapter and appends every response to a JSONL file."""

    def __init__(self, inner: ModelAdapter, path: Path) -> None:
        self._inner = inner
        self._path = path

    async def complete(self, request: CompletionRequest) -> RawCompletion:
        response = await self._inner.complete(request)
        record = {
            "fingerprint": request_fingerprint(request),
            "text": response.text,
            "tokens_in": response.tokens_in,
            "tokens_out": response.tokens_out,
            "model_id": response.model_id,
        }
        with self._path.open("a", encoding="utf-8") as handle:
            handle.write(json.dumps(record, ensure_ascii=False) + "\n")
        return response


class ReplayAdapter:
    """Serves recorded responses by request fingerprint."""

    def __init__(self, path: Path) -> None:
        self._records: dict[str, RawCompletion] = {}
        for line in path.read_text(encoding="utf-8").splitlines():
            if not line.strip():
                continue
            data = json.loads(line)
            self._records[data["fingerprint"]] = RawCompletion(
                text=data["text"],
                tokens_in=int(data["tokens_in"]),
                tokens_out=int(data["tokens_out"]),
                model_id=data["model_id"],
            )

    async def complete(self, request: CompletionRequest) -> RawCompletion:
        key = request_fingerprint(request)
        if key not in self._records:
            raise ReplayMiss(f"no recorded response for request {key[:12]}")
        return self._records[key]
