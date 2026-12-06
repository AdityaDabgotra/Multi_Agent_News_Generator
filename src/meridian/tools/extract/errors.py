"""Extraction errors with stable machine-readable codes."""

from __future__ import annotations

from meridian.core.errors import MeridianError

UNSUPPORTED_CONTENT_TYPE = "unsupported_content_type"
EMPTY_EXTRACTION = "empty_extraction"
PARSE_FAILED = "parse_failed"


class ExtractionError(MeridianError):
    """A page could not be turned into text. Never retryable as-is (the content is what it is)."""

    def __init__(self, code: str, detail: str) -> None:
        super().__init__(f"{code}: {detail}")
        self.code = code
        self.detail = detail
