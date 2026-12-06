"""Text helpers shared by every layer that handles untrusted text. Pure functions."""

from __future__ import annotations

import hashlib
import re
import unicodedata

# Control characters (except tab and newline), line/paragraph separators, bidi controls and
# zero-width characters.
INVISIBLE = re.compile(
    "[\u0000-\u0008\u000b-\u001f\u007f-\u009f\u00ad\u200b-\u200f\u2028-\u202e\u2060-\u206f\ufeff]"
)
_SPACES = re.compile(r"\s+")

# Document text: vertical tab and form feed are line breaks; other C0/C1 controls become spaces;
# zero-width, bidi and soft-hyphen characters vanish (so "foo\u200bbar" stays one word).
_LINE_BREAK_CONTROLS = re.compile("[\u000b\u000c\u2028\u2029\u0085]")
_CONTROLS = re.compile("[\u0000-\u0008\u000e-\u001f\u007f-\u009f]")
_ZERO_WIDTH = re.compile("[\u00ad\u200b-\u200f\u202a-\u202e\u2060-\u206f\ufeff]")
_UNICODE_SPACES = re.compile("[\u00a0\u1680\u2000-\u200a\u202f\u205f\u3000]")
_HORIZONTAL_RUNS = re.compile(r"[ \t]+")
_BLANK_LINES = re.compile(r"\n{3,}")


def clean_text(value: object, limit: int) -> str:
    """NFC-normalise, drop control/invisible characters, collapse whitespace, cut to ``limit``."""
    if not isinstance(value, str):
        return ""
    text = unicodedata.normalize("NFC", value)
    text = INVISIBLE.sub(" ", text)
    text = _SPACES.sub(" ", text).strip()
    if len(text) > limit:
        text = text[: limit - 1].rstrip() + "\u2026"
    return text


def normalize_document_text(text: str) -> str:
    """Canonical form of document text stored in snapshots. Idempotent.

    Keeps paragraph structure (single and double newlines) but removes everything that makes
    quoting unreliable: unicode composition differences (NFC), CR/LF variants, control and
    zero-width characters, exotic spaces, space runs, trailing spaces and long blank runs. All
    quote offsets in the system refer to text in this form, so it must never change afterwards.
    """
    text = unicodedata.normalize("NFC", text)
    text = text.replace("\r\n", "\n").replace("\r", "\n")
    text = _LINE_BREAK_CONTROLS.sub("\n", text)
    text = _CONTROLS.sub(" ", text)
    text = _ZERO_WIDTH.sub("", text)
    text = _UNICODE_SPACES.sub(" ", text)
    text = _HORIZONTAL_RUNS.sub(" ", text)
    text = "\n".join(line.strip() for line in text.split("\n"))
    text = _BLANK_LINES.sub("\n\n", text)
    return text.strip()


def sha256_hex(data: str | bytes) -> str:
    """SHA-256 of ``data`` (text is hashed as UTF-8), lowercase hex."""
    raw = data.encode("utf-8") if isinstance(data, str) else data
    return hashlib.sha256(raw).hexdigest()
