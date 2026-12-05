"""Cleaning of untrusted search text and URLs. Pure functions."""

from __future__ import annotations

import re
import unicodedata
from urllib.parse import parse_qsl, urlencode, urlsplit

from meridian.security import UrlBlocked, UrlPolicy, validate_url

# Control characters, line/paragraph separators, bidi controls and zero-width characters.
_INVISIBLE = re.compile(
    "[\u0000-\u0008\u000b-\u001f\u007f-\u009f\u00ad\u200b-\u200f\u2028-\u202e\u2060-\u206f\ufeff]"
)
_SPACES = re.compile(r"\s+")

_TRACKING_PARAMS = frozenset(
    {
        "fbclid", "gclid", "dclid", "msclkid", "yclid", "mc_cid", "mc_eid", "igshid", "_hsenc",
        "_hsmi", "mkt_tok", "ref_src", "ref_url", "spm", "cmpid", "ocid", "wt_mc", "s_cid",
    }
)  # fmt: skip
_TRACKING_PREFIXES = ("utm_", "pk_", "mtm_", "hsa_", "vero_")


def clean_text(value: object, limit: int) -> str:
    """NFC-normalise, drop control/invisible characters, collapse whitespace, cut to ``limit``."""
    if not isinstance(value, str):
        return ""
    text = unicodedata.normalize("NFC", value)
    text = _INVISIBLE.sub(" ", text)
    text = _SPACES.sub(" ", text).strip()
    if len(text) > limit:
        text = text[: limit - 1].rstrip() + "\u2026"
    return text


def sanitize_query(text: str) -> str:
    """Make claim-derived query text safe to pass to a metasearch engine.

    SearXNG-style engines give special meaning to words starting with ``!`` (engine/category
    "bangs", ``!!`` external redirects) and ``:`` (language/engine shortcuts). A query built from
    attacker-influenced claim text must not be able to switch engines or redirect, so such
    prefixes are removed from every word.
    """
    words = _SPACES.sub(" ", _INVISIBLE.sub(" ", unicodedata.normalize("NFC", text))).split()
    cleaned = [w.lstrip("!:") for w in words]
    return " ".join(w for w in cleaned if w)


def _is_tracking(name: str) -> bool:
    lowered = name.lower()
    return lowered in _TRACKING_PARAMS or lowered.startswith(_TRACKING_PREFIXES)


def canonicalize_url(url: str, policy: UrlPolicy | None = None) -> str | None:
    """Static-validate ``url`` and strip tracking parameters; None if it must not be used.

    A result URL is attacker-controlled input: anything that fails the SSRF policy (private
    addresses, odd IP spellings, other schemes, credentials, unusual ports) is dropped here, long
    before the Fetch Gateway would refuse it again at fetch time.
    """
    try:
        checked = validate_url(url.strip(), policy or UrlPolicy())
    except UrlBlocked:
        return None
    parts = urlsplit(checked.url)
    pairs = parse_qsl(parts.query, keep_blank_values=True)
    kept = [(k, v) for k, v in pairs if not _is_tracking(k)]
    if len(kept) == len(pairs):
        return checked.url  # nothing to strip: leave the query string byte-for-byte as it was
    return parts._replace(query=urlencode(kept, doseq=True)).geturl()


def dedupe_key(url: str) -> str:
    """Page identity for de-duplication: ignores scheme, ``www.``, trailing slash and host case."""
    parts = urlsplit(url)
    host = parts.hostname or ""
    host = host.removeprefix("www.")
    path = parts.path.rstrip("/") or "/"
    return f"{host}{path}" + (f"?{parts.query}" if parts.query else "")


def domain_of(url: str) -> str:
    host = urlsplit(url).hostname or ""
    return host.removeprefix("www.")
