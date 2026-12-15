"""Wrapping of untrusted external text before it is placed in a prompt.

This is DEFENCE IN DEPTH, not the primary control (the architectural split between quarantined
and privileged agents is). It guarantees that, whatever the text contains, the wrapped block has
exactly one opening and one closing delimiter, so injected text cannot "close" the data block and
start issuing instructions outside it.

Known limitation: look-alike Unicode characters for ``<`` are not normalized. The delimiter is
only a convention the model is told to respect.
"""

from __future__ import annotations

import re
import unicodedata

TAG = "untrusted_document"
DEFAULT_MAX_CHARS = 60_000

# Any form of the delimiter tag, e.g. "<untrusted_document", "</untrusted_document",
# "< / UNTRUSTED_DOCUMENT" (case and inner whitespace are ignored).
_TAG_PATTERN = re.compile(rf"<\s*/?\s*{TAG}", re.IGNORECASE)
_ATTR_UNSAFE = re.compile(r"[^A-Za-z0-9._:/@?&=%+#~-]")


def sanitize_text(text: str, *, max_chars: int = DEFAULT_MAX_CHARS) -> str:
    """Neutralize delimiter look-alikes, drop control characters, truncate."""
    cleaned = "".join(ch for ch in text if ch in ("\n", "\t") or unicodedata.category(ch) != "Cc")
    cleaned = _TAG_PATTERN.sub(lambda m: m.group(0).replace("<", "&lt;", 1), cleaned)
    if len(cleaned) > max_chars:
        cleaned = cleaned[:max_chars] + "\n[truncated]"
    return cleaned


def _safe_attr(value: str | None, limit: int = 200) -> str:
    if not value:
        return ""
    return _ATTR_UNSAFE.sub("_", value)[:limit]


def wrap_untrusted(
    text: str,
    *,
    doc_id: str,
    source: str | None = None,
    max_chars: int = DEFAULT_MAX_CHARS,
) -> str:
    """Return the text inside a single, well-formed ``<untrusted_document>`` block."""
    body = sanitize_text(text, max_chars=max_chars)
    return f'<{TAG} id="{_safe_attr(doc_id)}" source="{_safe_attr(source)}">\n{body}\n</{TAG}>'


def data_text(text: str, limit: int = 600) -> str:
    """Text that goes into a prompt as DATA: control characters and angle brackets removed."""
    cleaned = sanitize_text(text, max_chars=limit)
    return " ".join(cleaned.replace("<", "(").replace(">", ")").split())
