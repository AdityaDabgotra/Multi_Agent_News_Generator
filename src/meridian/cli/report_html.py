# ruff: noqa: E501
"""The results of one article check as a self-contained HTML page (pure: data in, text out).

Everything shown comes from web pages or a model, so all of it is escaped, and only http and https
addresses become links.
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass
from datetime import date
from html import escape

# label -> (words for a reader, colour class)
LABELS = {
    "strongly_supported": ("Strongly supported", "good"),
    "supported": ("Supported", "good"),
    "partially_supported": ("Partly supported", "warn"),
    "mixed_evidence": ("Mixed evidence", "warn"),
    "outdated_or_misleading_context": ("Old or misleading context", "warn"),
    "contradicted": ("Contradicted", "bad"),
    "unverified": ("Unverified", "none"),
    "insufficient_evidence": ("Not enough evidence", "none"),
    "needs_context": ("Needs context", "warn"),
}
SKIP_REASONS = {
    "not_verifiable": "not a checkable fact",
    "low_check_worthiness": "low priority",
    "over_limit": "over the claim limit",
}
_STYLE = """
:root{color-scheme:light dark;--bg:#fff;--fg:#1d1d1f;--muted:#666;--line:#ddd;--good:#17703a;--warn:#8a5a00;--bad:#b3261e}
@media (prefers-color-scheme:dark){:root{--bg:#141416;--fg:#eee;--muted:#aaa;--line:#333;--good:#6fd394;--warn:#f0c060;--bad:#ff8a80}}
body{margin:0 auto;max-width:46rem;padding:1.5rem;background:var(--bg);color:var(--fg);font:16px/1.55 system-ui,sans-serif;overflow-wrap:anywhere}
section{border-top:1px solid var(--line);padding:1rem 0}h1{font-size:1.4rem}h2{font-size:1.1rem}
.label{font-weight:700}.good{color:var(--good)}.warn{color:var(--warn)}.bad{color:var(--bad)}.none,.muted{color:var(--muted)}
blockquote{margin:.3rem 0;padding-left:.8rem;border-left:3px solid var(--line)}a{color:inherit}
"""


@dataclass(frozen=True)
class Quote:
    kind: str
    publisher: str
    text: str
    url: str


@dataclass(frozen=True)
class CheckedClaim:
    text: str
    label: str | None = None  # None: it was not researched; see ``note``
    rule: str = ""
    support: int = 0
    refute: int = 0
    quotes: tuple[Quote, ...] = ()
    missing: tuple[str, ...] = ()
    timing: str | None = None
    note: str | None = None
    near: tuple[Quote, ...] = ()  # passages found but not counted; ``kind`` says why
    pages: str | None = None  # what happened to the pages


def _link(url: str, words: str) -> str:
    if url.lower().startswith(("http://", "https://")):
        return f'<a href="{escape(url)}" rel="noopener noreferrer">{escape(words)}</a>'
    return escape(words)


def _section(number: int, claim: CheckedClaim) -> str:
    parts = [f"<section><h2>{number}. {escape(claim.text)}</h2>"]
    if claim.label is None:
        parts.append(f'<p class="muted">{escape(claim.note or "Not researched.")}</p>')
    else:
        words, colour = LABELS.get(claim.label, (claim.label.replace("_", " "), "none"))
        parts.append(
            f'<p><span class="label {colour}">{escape(words)}</span> <span class="muted">· independent sources: '
            f"{claim.support} for, {claim.refute} against · rule {escape(claim.rule)}</span></p>"
        )
        for quote in claim.quotes:
            parts.append(
                f"<p><strong>{escape(quote.kind)}</strong> · {_link(quote.url, quote.publisher)}</p>"
                f"<blockquote>{escape(quote.text)}</blockquote>"
            )
        if claim.near:
            parts.append('<p class="muted">Found, but not counted as proof either way:</p>')
            for quote in claim.near:
                parts.append(
                    f'<p class="muted">{_link(quote.url, quote.publisher)} · {escape(quote.kind)}</p>'
                    f'<blockquote class="muted">{escape(quote.text)}</blockquote>'
                )
        if claim.pages:
            parts.append(f'<p class="muted">{escape(claim.pages)}</p>')
        if claim.timing:
            parts.append(f'<p class="muted">{escape(claim.timing)}</p>')
        if claim.missing:
            items = "".join(f"<li>{escape(m)}</li>" for m in claim.missing)
            parts.append(f'<p class="muted">What is missing:</p><ul class="muted">{items}</ul>')
    parts.append("</section>")
    return "".join(parts)


def render_report(
    source: str, published: date, claims: Sequence[CheckedClaim], skipped: Sequence[tuple[str, str]]
) -> str:
    """``skipped`` is (claim text, reason) for the claims that were not selected."""
    body = [
        "<h1>Claim check</h1>",
        f'<p class="muted">Article: {_link(source, source)} · dated {published.isoformat()}</p>',
        '<p class="muted">Each claim has its own verdict; there is none for the article as a whole. '
        "Labels are drafts from uncalibrated, automated checks. Read the quotes before relying on them.</p>",
        *(_section(n, c) for n, c in enumerate(claims, start=1)),
    ]
    if skipped:
        items = "".join(
            f"<li>{escape(text)} <span class='muted'>({escape(SKIP_REASONS.get(why, why))})</span></li>"
            for text, why in skipped
        )
        body.append(f"<section><h2>Not checked</h2><ul>{items}</ul></section>")
    return (
        '<!doctype html>\n<html lang="en"><head><meta charset="utf-8">'
        '<meta name="viewport" content="width=device-width, initial-scale=1">'
        f"<title>Claim check</title><style>{_STYLE}</style></head><body>{''.join(body)}</body></html>\n"
    )
