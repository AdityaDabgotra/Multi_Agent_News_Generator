"""The adapter interface every provider implements."""

from __future__ import annotations

from typing import Protocol

from meridian.models.types import CompletionRequest, RawCompletion


class ModelAdapter(Protocol):
    async def complete(self, request: CompletionRequest) -> RawCompletion:
        """Perform one completion. Raise a ProviderError subclass on failure."""
        ...
