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
:root{color-scheme:light dark;--bg:#f4f7fc;--panel:#fff;--fg:#0f182c;--muted:#516078;--line:#d6dfec;--good:#087b55;--warn:#925309;--bad:#b42445;--blue:#205cd7}
@media(prefers-color-scheme:dark){:root{--bg:#060910;--panel:#0e1420;--fg:#f3f6ff;--muted:#a4b1c7;--line:#273144;--good:#6ce3b8;--warn:#ffcb72;--bad:#fda4af;--blue:#84b1ff}}
body{margin:auto;max-width:54rem;padding:clamp(1rem,4vw,2.5rem);background:var(--bg);color:var(--fg);font:15px/1.65 system-ui,sans-serif;overflow-wrap:anywhere}
header{padding-bottom:.75rem}
header small{font:12px monospace;color:var(--blue);text-transform:uppercase;letter-spacing:.15em}
section{border:1px solid var(--line);border-radius:1.1rem;background:var(--panel);margin-bottom:1rem;padding:clamp(1rem,3vw,1.75rem)}
h1,h2{letter-spacing:-.035em;line-height:1.25;margin:.3rem 0}
h1{font-size:2.1rem}h2{font-size:1.25rem}
.label{display:inline-block;font-weight:600;font-size:.8rem;padding:.2rem .65rem;border-radius:2rem;border:1px solid currentColor}
.good{color:var(--good)}.warn{color:var(--warn)}.bad{color:var(--bad)}.none,.muted{color:var(--muted)}
blockquote{margin:.5rem 0;padding:1rem;border-radius:.1rem .7rem .7rem .1rem;background:var(--bg);border-left:3px solid var(--blue);font:1.1rem/1.65 Georgia,serif}
a{color:var(--blue);text-underline-offset:3px}
details{margin-top:.85rem}summary{cursor:pointer;color:var(--blue);font-weight:600}
@media(prefers-reduced-motion:no-preference){@keyframes appear{from{opacity:0;transform:translateY(8px)}}section{animation:appear .35s ease-out}}
@media print{section{break-inside:avoid}body{padding:0}}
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
            f'<p><span class="label {colour}">{escape(words)}</span> <span class="muted">· independent sources · '
            f"{claim.support} for, {claim.refute} against · rule {escape(claim.rule)}</span></p>"
        )
        for quote in claim.quotes:
            parts.append(
                f"<p><strong>{escape(quote.kind)}</strong> · {_link(quote.url, quote.publisher)}</p>"
                f"<blockquote>{escape(quote.text)}</blockquote>"
            )
        if claim.near:
            parts.append('<p class="muted">Additional passages excluded from the verdict</p>')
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
            parts.append(f'<p class="muted">What is missing</p><ul class="muted">{items}</ul>')
    parts.append("</section>")
    return "".join(parts)


def render_report(
    source: str, published: date, claims: Sequence[CheckedClaim], skipped: Sequence[tuple[str, str]]
) -> str:
    """``skipped`` is (claim text, reason) for the claims that were not selected."""
    body = [
        "<header><small>Meridian · Verification</small><h1>Claim check</h1>",
        f'<p class="muted">{_link(source, source)} · dated {published.isoformat()}</p>',
        '<p class="muted">Verdicts apply to individual claims only. '
        "Labels are drafts from uncalibrated, automated checks. Read the quotes before relying on them.</p></header>",
        *(_section(n, c) for n, c in enumerate(claims, start=1)),
    ]
    if skipped:
        items = "".join(
            f"<li>{escape(text)} <span class='muted'>({escape(SKIP_REASONS.get(why, why))})</span></li>"
            for text, why in skipped
        )
        body.append(f"<section><details><summary>Not checked ({len(skipped)})</summary><ul>{items}</ul></details></section>")
    return (
        '<!doctype html>\n<html lang="en"><head><meta charset="utf-8">'
        '<meta name="viewport" content="width=device-width, initial-scale=1">'
        f"<title>Claim check</title><style>{_STYLE}</style></head><body>{''.join(body)}</body></html>\n"
    )
