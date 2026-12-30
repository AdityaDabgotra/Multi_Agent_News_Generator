# ruff: noqa: E501
"""A local web interface for Meridian:
1. `/`       — Check an article or link for factual verification.
2. `/studio` — Topic News Studio: scan the web on a topic, view full articles with author &
               publish date, generate summaries, select sources to create polished news, and
               pitch to target publishers / news portals.

    python -m meridian.cli.web --config config/models.openai.yaml --provider tavily \\
        --tavily-topic news --cache data/webcache
"""

from __future__ import annotations

import argparse
import asyncio
import os
import secrets
import sys
import threading
from collections.abc import Callable, Sequence
from dataclasses import dataclass, field
from html import escape
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any, TextIO
from urllib.parse import parse_qs, urlsplit
from uuid import UUID

from meridian.agents.a04_research import (
    TIER_LABELS,
    FetchPort,
    SearchPort,
    SourceTierConfig,
    classify_source_tier,
    load_source_tiers,
)
from meridian.agents.a12_writer import Genre
from meridian.agents.a18_pitcher import PublisherProfile, default_publishers, load_publishers
from meridian.cli import analyze_article
from meridian.cli.replay import ReplayCache, ReplayFetch, ReplaySearch
from meridian.cli.try_research import close_all, open_fetch, open_search
from meridian.core import SystemClock, load_dotenv
from meridian.models import ModelRouter, build_router, load_models_config
from meridian.orchestration import (
    QUICK_DRAFT_MAX_SOURCE_CHARS,
    DiscoveredNewsItem,
    PitchDeliveryOutcome,
    QuickDraftResult,
    TopicNewsPackage,
    describe_sources,
    discover_topic_news,
    generate_and_polish_news,
    generate_quick_draft,
    pitch_news_to_publishers,
    summarize_discovered_item,
)

MAX_BODY_BYTES = 200_000
MAX_TOPIC_CHARS = 200
MAX_DRAIN_BYTES = 1_048_576  # drain bounded rejected bodies so Windows clients read 403/413 cleanly
# runs one check: (arguments of analyze_article, where to write progress) -> exit code
Runner = Callable[[Sequence[str], TextIO], int]

_BASE_STYLE = """
<style>
:root{color-scheme:dark;--bg:#060910;--panel:#0e1420;--line:#273144;--fg:#f3f6ff;--muted:#a4b1c7;--blue:#83b1ff;accent-color:#3477fa}
*{box-sizing:border-box}
html{scroll-behavior:smooth}
body{max-width:70rem;padding:0 clamp(1rem,4vw,3rem) 5rem;margin:auto;font:16px/1.6 "Segoe UI",system-ui,sans-serif;background:var(--bg);color:var(--fg);overflow-wrap:anywhere}
nav,.brand,.actions,.steps{display:flex;align-items:center;gap:.75rem;flex-wrap:wrap}
nav{padding:1.1rem 0;border-bottom:1px solid var(--line);margin-bottom:3rem}
a{color:var(--blue);text-underline-offset:4px}
nav a,.steps a{padding:.5rem 1rem;border-radius:2rem;color:var(--muted);text-decoration:none;font-size:.9rem;font-weight:600}
nav a[aria-current],nav a:hover,.steps a:hover{color:white;background:#1b2b46}
.brand{margin-right:auto;font-size:1.45rem;font-weight:700;letter-spacing:-.05em}
.orb,.orb:after,.orb:before{display:block;border:2px solid;border-radius:50%}
.orb{width:32px;height:32px;position:relative;transform:rotate(34deg)}
.orb:after,.orb:before{content:"";position:absolute;inset:-2px 5px}
.orb:after{inset:0 13px;border-width:1px}
header{position:relative;isolation:isolate;overflow:hidden;padding:2.2rem 0}
header:before{content:"";position:absolute;z-index:-1;top:30%;right:-12%;width:49%;aspect-ratio:1;border-radius:50%;border:1px solid #74caff;background:repeating-radial-gradient(ellipse at center,transparent 0 26px,#347cff70 27px 28px),#08153b;box-shadow:0 0 40px #236afe99,inset 0 0 40px #236afe;transform:rotate(-30deg) scaleX(1.2);mask-image:linear-gradient(130deg,black,transparent 69%)}
header small{font:12px monospace;color:var(--blue);text-transform:uppercase;letter-spacing:.15em}
h1,h2,h3{line-height:1.18;letter-spacing:-.04em;margin:0 0 1rem;text-wrap:balance}
h1{font-size:clamp(2.25rem,5vw,3.7rem);margin:.6rem 0}
h2{font-size:1.45rem}
h3{font:600 1.55rem/1.3 Georgia,serif;letter-spacing:-.025em}
header p,.meta{color:var(--muted);margin:.4rem 0;max-width:58ch}
.meta{font-size:.9rem;max-width:none}
.steps{position:sticky;top:0;padding:.8rem 0;background:var(--bg);z-index:1;gap:.2rem}
.steps a{border:1px solid var(--line)}
.card,form[action="/check"]{background:var(--panel);border:1px solid var(--line);border-radius:1.35rem;padding:clamp(1rem,3.5vw,2.3rem);margin:1rem 0 2rem;scroll-margin-top:7rem}
.card .card{background:var(--bg);margin:1rem 0;padding:1.4rem}
form:not([action="/studio/summarize"]){display:grid;gap:1.2rem;grid-template-columns:repeat(2,minmax(0,1fr))}
form p{margin:0;grid-column:1/-1}
form p:has(select),form p:has(input[type=checkbox]){grid-column:auto}
form p:has(input[type=number]){grid-column:1}
form p:has(input[type=number])+p:has(button){grid-column:2;align-self:end;text-align:right}
label,summary{font-weight:600;font-size:.92rem}
label:has(input[type=checkbox]){display:flex;align-items:start;gap:.6rem;background:var(--bg);border:1px solid var(--line);border-radius:.8rem;padding:1rem;height:100%;cursor:pointer}
label:has(:checked){border-color:#387af5;background:#112444}
input,textarea,select,button{border:1px solid var(--line);padding:.75rem 1rem;font:inherit;color:inherit;border-radius:.8rem;background:var(--bg)}
input:not([type=checkbox]),textarea,select{display:block;width:100%;font-weight:400;margin-top:.4rem}
input[type=number]{max-width:8rem}
textarea{resize:vertical}
button{background:linear-gradient(105deg,#3175ff,#1c55ef);color:white;cursor:pointer;font-size:.95rem;font-weight:600;transition:.2s}
button:hover{transform:translateY(-2px);filter:brightness(1.15)}
:focus-visible{outline:2px solid var(--blue);outline-offset:4px}
summary{cursor:pointer;color:var(--blue);margin-top:1rem}
details[open] pre{font:1.1rem/1.7 Georgia,serif}
pre{white-space:pre-wrap;overflow-wrap:anywhere;background:#080e19;padding:1.25rem;border-radius:1rem;font-size:.85rem}
.bad,.good{padding:.9rem 1rem;border-radius:.8rem;color:#fda4af;background:#371622}
.good{color:#73e7be;background:#0e2b28}
@media(max-width:650px){
.brand{width:100%}nav{margin-bottom:1rem}header:before{opacity:.25}nav a,.steps a{padding:.4rem .65rem}
form:not([action="/studio/summarize"]){display:block}form p+p{margin-top:1rem}button{width:100%}
}
@media(prefers-reduced-motion:no-preference){
@keyframes enter{from{opacity:0;transform:translateY(12px)}}
header,.card,form[action="/check"],details[open] pre{animation:enter .45s ease-out}
}
@media(prefers-reduced-motion:reduce){html{scroll-behavior:auto}button{transition:none}}
</style>
"""


def _header(*, studio: bool) -> str:
    links = (("/studio", "News Studio"), ("/", "Fact-check"))
    current = "/studio" if studio else "/"
    nav = "".join(
        f'<a href="{url}" aria-current="page">{label}</a>' if url == current else f'<a href="{url}">{label}</a>'
        for url, label in links
    )
    title = "Topic News Studio" if studio else "Check an article"
    intro = (
        "Scan a topic, pick your sources and prepare a draft for review."
        if studio
        else "Compare key claims against independent reporting."
    )
    return (
        '<nav><span class="brand"><span class="orb" aria-hidden="true"></span>Meridian</span>'
        f"{nav}</nav><header><small>Local newsroom</small><h1>{title}</h1><p>{intro}</p></header>"
    )


class Log:
    """Progress text written by the check thread and read by page requests."""

    def __init__(self) -> None:
        self._parts: list[str] = []
        self._lock = threading.Lock()

    def write(self, text: str) -> int:
        with self._lock:
            self._parts.append(text)
        return len(text)

    def flush(self) -> None:
        return None

    def text(self) -> str:
        with self._lock:
            return "".join(self._parts)


@dataclass
class Job:
    number: int
    source: str
    log: Log = field(default_factory=Log)
    done: bool = False
    report: Path | None = None


class TopicStudio:
    """Stateful single-user controller for Topic Discovery -> Summarize -> Synthesize -> Pitch."""

    def __init__(
        self,
        folder: Path,
        *,
        config_path: str = "config/models.yaml",
        tools_config: str = "config/tools.yaml",
        publishers_path: str = "config/publishers.yaml",
        sources_config: str = "config/sources.yaml",
        max_source_chars: int = QUICK_DRAFT_MAX_SOURCE_CHARS,
        provider: str | None = None,
        tavily_topic: str | None = None,
        cache_dir: str | None = None,
        search: SearchPort | None = None,
        fetch: FetchPort | None = None,
        router: ModelRouter | None = None,
        deterministic_only: bool = False,
    ) -> None:
        self.folder = folder
        self.config_path = config_path
        self.tools_config = tools_config
        self.publishers_path = publishers_path
        self.sources_config = sources_config
        self.max_source_chars = max_source_chars
        self.provider = provider
        self.tavily_topic = tavily_topic
        self.cache_dir = cache_dir
        self._injected_search = search
        self._injected_fetch = fetch
        self._injected_router = router
        self.deterministic_only = deterministic_only
        self._lock = threading.Lock()

        self.topic: str = ""
        self.discovered: list[DiscoveredNewsItem] = []
        self.discovery_warnings: list[str] = []
        self.package: TopicNewsPackage | None = None
        self.quick_draft: QuickDraftResult | None = None
        self.last_mode: str = "quick"
        self.pitches: list[PitchDeliveryOutcome] = []
        self.status_message: str | None = None

    def source_tiers(self) -> SourceTierConfig:
        path = Path(self.sources_config)
        if path.exists():
            return load_source_tiers(path)
        return SourceTierConfig()

    def publishers(self) -> dict[str, PublisherProfile]:
        path = Path(self.publishers_path)
        if path.exists():
            return load_publishers(path)
        return default_publishers()

    def _make_router(self) -> tuple[ModelRouter, Any | None]:
        if self._injected_router is not None:
            return self._injected_router, None
        cfg = load_models_config(self.config_path)
        bundle = build_router(cfg, environ=os.environ)
        return bundle.router, bundle

    async def _with_ports(self, fn: Callable[[SearchPort, FetchPort], Any]) -> Any:
        clock = SystemClock()
        closers: list[Any] = []
        args = argparse.Namespace(
            tools_config=self.tools_config,
            provider=self.provider,
            tavily_topic=self.tavily_topic,
            store_dir=None,
            no_robots=False,
        )
        try:
            search = self._injected_search or open_search(args, os.environ, None, closers)
            fetch = self._injected_fetch or await open_fetch(args, clock, closers)
            if self.cache_dir and (self._injected_search is None or self._injected_fetch is None):
                cache = ReplayCache(Path(self.cache_dir))
                if self._injected_fetch is None:
                    fetch = ReplayFetch(fetch, cache)
                if self._injected_search is None:
                    search = ReplaySearch(
                        search, cache, self.provider or "configured", self.tavily_topic or "general"
                    )
            return await fn(search, fetch)
        finally:
            await close_all(closers)

    def discover(self, topic: str, max_pages: int = 4) -> str | None:
        cleaned = " ".join(topic.split())
        if len(cleaned) < 3:
            return "Enter a topic of at least 3 characters."
        if len(cleaned) > MAX_TOPIC_CHARS:
            return f"The topic is too long (at most {MAX_TOPIC_CHARS} characters)."
        if not 1 <= max_pages <= 10:
            return "Choose 1 to 10 articles."

        async def go() -> Any:
            return await self._with_ports(
                lambda s, f: discover_topic_news(cleaned, search=s, fetch=f, max_pages=max_pages)
            )

        with self._lock:
            result = asyncio.run(go())
            self.topic = result.topic
            self.discovered = list(result.items)
            self.discovery_warnings = list(result.warnings)
            self.package = None
            self.quick_draft = None
            self.pitches = []
            self.status_message = (
                f"Found {len(self.discovered)} article(s) on {self.topic!r}."
                if self.discovered
                else f"No articles extracted for {self.topic!r}."
            )
        return None

    def summarize(self, article_id_str: str) -> str | None:
        try:
            target_id = UUID(article_id_str)
        except ValueError:
            return "Invalid article id."

        with self._lock:
            idx = next(
                (i for i, item in enumerate(self.discovered) if item.article_id == target_id), None
            )
            if idx is None:
                return "Article not found in current discovery results."
            item = self.discovered[idx]
            router, bundle = self._make_router()

            async def go() -> DiscoveredNewsItem:
                try:
                    return await summarize_discovered_item(
                        item, router, deterministic_only=self.deterministic_only
                    )
                finally:
                    if bundle is not None:
                        await bundle.aclose()

            updated = asyncio.run(go())
            self.discovered[idx] = updated
            self.status_message = f"Generated summary for: {updated.title}"
        return None

    def generate(
        self,
        selected_ids: Sequence[str],
        genre: str,
        angle: str,
        words: int = 200,
        mode: str = "deep",
    ) -> str | None:
        if not selected_ids:
            return "Select at least one discovered news article."
        if mode not in ("quick", "deep"):
            return "Unsupported generation mode."
        wanted: set[UUID] = set()
        for raw in selected_ids:
            try:
                wanted.add(UUID(raw))
            except ValueError:
                return "Invalid article selection."
        if genre not in ("news", "profile", "commentary", "explainer", "verification_report"):
            return "Unsupported genre."
        typed_genre: Genre = genre  # type: ignore[assignment]
        target_words = min(1000, max(50, int(words)))

        with self._lock:
            chosen = [item for item in self.discovered if item.article_id in wanted]
            if not chosen:
                return "Selected articles were not found."
            router, bundle = self._make_router()

            if mode == "quick":
                tiers = self.source_tiers()

                async def go_quick() -> QuickDraftResult:
                    try:
                        return await generate_quick_draft(
                            self.topic or chosen[0].title,
                            chosen,
                            router,
                            genre=typed_genre,
                            angle=angle,
                            words=target_words,
                            max_source_chars=self.max_source_chars,
                            tier_config=tiers,
                        )
                    finally:
                        if bundle is not None:
                            await bundle.aclose()

                qd = asyncio.run(go_quick())
                self.quick_draft = qd
                self.package = None
                self.last_mode = "quick"
                self.pitches = []
                if qd.refused:
                    self.status_message = f"Quick draft failed: {qd.refusal_reason}"
                    return qd.refusal_reason or "Quick draft failed."
                self.status_message = (
                    f"Quick draft ready (not independently verified): {qd.word_count} / "
                    f"{qd.target_words} words in {qd.duration_seconds:.1f}s "
                    f"({qd.model_calls} model call(s))."
                )
                return None

            async def go() -> TopicNewsPackage:
                try:
                    return await generate_and_polish_news(
                        self.topic or chosen[0].title,
                        chosen,
                        router,
                        genre=typed_genre,
                        angle=angle,
                        words=target_words,
                        deterministic_only=self.deterministic_only,
                    )
                finally:
                    if bundle is not None:
                        await bundle.aclose()

            pkg = asyncio.run(go())
            self.package = pkg
            self.quick_draft = None
            self.last_mode = "deep"
            self.pitches = []
            if pkg.editorial.refused or pkg.editorial.gate is None:
                self.status_message = f"Draft refused: {pkg.editorial.refusal_reason}"
            else:
                art = pkg.editorial.gate.article
                self.status_message = (
                    f"Generated & polished {art.genre}: {sum(len(s.text.split()) for s in art.sentences)} "
                    f"of about {target_words} words ({pkg.editorial.revisions} revision(s), "
                    f"gate={pkg.editorial.gate.decision})."
                )
                failed = [w for w in pkg.warnings if w.startswith("write_news failed")]
                if failed:
                    self.status_message = (
                        "The writer model failed, so this is only a list of claims, not an "
                        f"article. Generate again. Reason: {failed[0]}"
                    )
        return None

    def pitch(
        self,
        publisher_ids: Sequence[str],
        editor_note: str,
        custom_name: str = "",
        custom_email: str = "",
        custom_portal: str = "",
    ) -> str | None:
        with self._lock:
            selected_set: set[UUID]
            if self.quick_draft is not None:
                if self.quick_draft.refused or self.quick_draft.article is None:
                    return "Generate a news article before pitching."
                article = self.quick_draft.article
                selected_set = set(self.quick_draft.selected_article_ids)
            elif self.package is not None and self.package.editorial.gate is not None:
                if self.package.editorial.gate.decision == "rejected":
                    return "This draft failed the editorial checks, so it cannot be pitched."
                article = self.package.editorial.gate.article
                selected_set = set(self.package.selected_article_ids)
            else:
                return "Generate a polished news article before pitching."
            catalog = self.publishers()
            targets: list[PublisherProfile] = [
                catalog[pid] for pid in dict.fromkeys(publisher_ids) if pid in catalog
            ]
            if custom_name.strip():
                try:
                    targets.append(
                        PublisherProfile(
                            publisher_id="custom_portal",
                            name=" ".join(custom_name.split())[:120],
                            desk="Editorial Submissions",
                            beats=("general",),
                            tone="clear journalistic pitch",
                            max_words=180,
                            submission_email=custom_email.strip() or None,
                            portal_url=custom_portal.strip() or None,
                        )
                    )
                except ValueError:
                    return (
                        "The contact email or submission link is not valid. Use a plain address "
                        "such as editor@portal.example and a link starting with https://."
                    )
            if not targets:
                return "Select at least one publisher or enter a custom portal."
            router, bundle = self._make_router()
            source_urls = [item.url for item in self.discovered if item.article_id in selected_set]

            async def go() -> list[PitchDeliveryOutcome]:
                try:
                    return await pitch_news_to_publishers(
                        article,
                        targets,
                        router,
                        editor_note=editor_note,
                        source_urls=source_urls,
                        pitch_dir=self.folder / "pitches",
                        deterministic_only=self.deterministic_only,
                    )
                finally:
                    if bundle is not None:
                        await bundle.aclose()

            self.pitches = asyncio.run(go())
            self.status_message = f"Prepared {len(self.pitches)} pitch(es)."
        return None

    def page(self, token: str, problem: str | None = None) -> str:
        with self._lock:
            topic = self.topic
            discovered = list(self.discovered)
            warnings = list(self.discovery_warnings)
            package = self.package
            quick_draft = self.quick_draft
            pitches = list(self.pitches)
            status_msg = self.status_message
            catalog = self.publishers()
            tiers = self.source_tiers()

        parts = [_header(studio=True)]
        if discovered:
            parts.append(
                '<div class="steps"><a href="#scan">Scan</a><a href="#sources">Sources</a>'
                '<a href="#generate">Generate</a>'
                + ('<a href="#article">Article</a>' if quick_draft or (package and package.editorial.gate) else "")
                + ('<a href="#pitches">Pitches</a>' if pitches else "")
                + "</div>"
            )
        if problem:
            parts.append(f'<p class="bad">{escape(problem)}</p>')
        if status_msg:
            parts.append(f'<p class="good">{escape(status_msg)}</p>')
        for w in warnings:
            parts.append(f'<p class="meta">Warning: {escape(w)}</p>')

        parts.append(
            '<div class="card" id="scan"><h2>What are you covering?</h2>'
            '<form method="post" action="/studio/discover">'
            f'<input type="hidden" name="token" value="{token}">'
            f'<p><label>Topic<br><input type="text" name="topic" value="{escape(topic)}" placeholder="e.g. central bank interest rate decision"></label></p>'
            '<p><label>Max articles <input type="number" name="max_pages" value="4" min="1" max="10"></label></p>'
            "<p><button>Scan for news →</button></p></form></div>"
        )

        if discovered:
            parts.append('<div class="card" id="sources"><h2>Source library</h2>')
            for item in discovered:
                pub_date = (
                    item.published_at.date().isoformat() if item.published_at else "Unknown date"
                )
                author = item.author or "Unknown author"
                tier_label = TIER_LABELS[classify_source_tier(item.url or item.publisher, tiers)]
                parts.append(
                    '<div class="card">'
                    f"<h3>{escape(item.title)}</h3>"
                    f'<p class="meta"><strong>Author:</strong> {escape(author)} | '
                    f"<strong>Published:</strong> {escape(pub_date)} | "
                    f"<strong>Publisher:</strong> {escape(item.publisher)} ({escape(tier_label)}) | "
                    f"<strong>URL:</strong> {escape(item.url)}</p>"
                )
                if item.summary:
                    parts.append(f"<p><strong>Summary:</strong> {escape(item.summary)}</p>")
                    if item.key_points:
                        bullets = "".join(f"<li>{escape(pt)}</li>" for pt in item.key_points)
                        parts.append(f"<ul>{bullets}</ul>")
                parts.append(
                    '<form method="post" action="/studio/summarize">'
                    f'<input type="hidden" name="token" value="{token}">'
                    f'<input type="hidden" name="article_id" value="{item.article_id}">'
                    "<button>Generate Summary</button></form>"
                    f"<details><summary>Read full article ({len(item.full_text)} chars)</summary>"
                    f"<pre>{escape(item.full_text)}</pre></details></div>"
                )

            parts.append(
                '</div><div class="card" id="generate"><h2>Choose sources and set up your draft</h2>'
                '<form method="post" action="/studio/generate">'
                f'<input type="hidden" name="token" value="{token}">'
            )
            for item in discovered:
                pub_date = (
                    item.published_at.date().isoformat() if item.published_at else "Unknown date"
                )
                parts.append(
                    f'<p><label><input type="checkbox" name="selected" value="{item.article_id}" checked> '
                    f"{escape(item.title)} ({escape(item.publisher)}, {escape(pub_date)})</label></p>"
                )
            parts.append(
                '<p><label>Mode <select name="mode">'
                '<option value="quick" selected>Quick draft (not independently verified)</option>'
                '<option value="deep">Deep verify</option>'
                "</select></label></p>"
                '<p><label>Genre <select name="genre">'
                '<option value="news">news</option>'
                '<option value="explainer">explainer</option>'
                '<option value="profile">profile</option>'
                '<option value="commentary">commentary</option>'
                '<option value="verification_report">verification_report</option>'
                "</select></label></p>"
                '<p><label>Target words <input type="number" name="words" value="200" min="50" max="1000"></label></p>'
                '<p><label>Optional angle / focus<br><input type="text" name="angle" placeholder="e.g. consumer and market impact"></label></p>'
                "<p><button>Generate Article</button></p></form></div>"
            )

        if quick_draft is not None:
            if quick_draft.refused:
                parts.append(
                    '<div class="card" id="article"><h2>Quick draft failed</h2>'
                    f'<p class="bad">{escape(quick_draft.refusal_reason or "Unknown error")}</p></div>'
                )
            else:
                parts.append(
                    '<div class="card" id="article"><h2>Quick draft (not independently verified)</h2>'
                    f'<p class="meta"><strong>Model:</strong> {escape(quick_draft.model_id or "unknown")} | '
                    f"<strong>Words:</strong> {quick_draft.word_count} / {quick_draft.target_words} | "
                    f"<strong>Time:</strong> {quick_draft.duration_seconds:.1f}s | "
                    f"<strong>Calls:</strong> {quick_draft.model_calls}</p>"
                    f"<h3>{escape(quick_draft.headline)}</h3>"
                )
                for paragraph in quick_draft.paragraphs:
                    parts.append(f"<p>{escape(paragraph)}</p>")
                parts.append("<h4>Sources</h4><ol>")
                for s in quick_draft.sources:
                    parts.append(
                        f'<li><a href="{escape(s.url)}">{escape(s.title)}</a> '
                        f"({escape(s.publisher)} — {escape(s.tier_label)})</li>"
                    )
                parts.append("</ol><h4>Check before publishing</h4><ul>")
                for check in quick_draft.check_items:
                    corr = f" — Correction: {check.correction}" if check.correction else ""
                    parts.append(
                        f"<li><strong>[{escape(check.location)}]</strong> {escape(check.issue)}"
                        f"{escape(corr)}</li>"
                    )
                parts.append("</ul>")
                parts.append(
                    '</div><div class="card"><h2>Prepare pitches</h2>'
                    '<form method="post" action="/studio/pitch">'
                    f'<input type="hidden" name="token" value="{token}">'
                )
                for pid, prof in catalog.items():
                    parts.append(
                        f'<p><label><input type="checkbox" name="publisher_ids" value="{escape(pid)}"> '
                        f"{escape(prof.name)} — {escape(prof.desk)} ({escape(prof.submission_email or prof.portal_url or '')})</label></p>"
                    )
                parts.append(
                    '<p><label>Custom publisher / portal name (optional)<br><input type="text" name="custom_name" placeholder="e.g. Global News Desk"></label></p>'
                    '<p><label>Custom contact email (optional)<br><input type="text" name="custom_email" placeholder="editor@portal.example"></label></p>'
                    '<p><label>Custom portal URL (optional)<br><input type="url" name="custom_portal" placeholder="https://portal.example/submit"></label></p>'
                    '<p><label>Editor note<br><input type="text" name="editor_note" placeholder="Why this fits your desk"></label></p>'
                    "<p><button>Draft pitches →</button></p></form></div>"
                )

        if package is not None and package.editorial.gate is not None:
            gate = package.editorial.gate
            art = gate.article
            parts.append(
                '<div class="card" id="article"><h2>Final Polished News Article</h2>'
                f'<p class="meta"><strong>Status:</strong> {escape(art.status)} | '
                f"<strong>Gate:</strong> {escape(gate.decision)} | "
                f"<strong>Polish revisions:</strong> {package.editorial.revisions}</p>"
                f"<h3>{escape(art.headline)}</h3>"
            )
            for sentence in art.sentences:
                parts.append(f"<p>{escape(sentence.text)}</p>")
            parts.append("<h4>Claim verdicts</h4><ul>")
            for entry in package.ledger:
                sources = "".join(
                    f"<li>{escape(line)}</li>"
                    for line in describe_sources(entry.claim, entry.evidence)
                )
                parts.append(
                    f"<li><strong>{escape(entry.verification.label.value)}</strong> "
                    f"{escape(entry.claim.text)} "
                    f'<ul class="meta">{sources}</ul></li>'
                )
            parts.append("</ul>")
            for warning in package.warnings:
                parts.append(f'<p class="meta">Warning: {escape(warning)}</p>')
            if art.unknowns:
                parts.append("<h4>Disclosures &amp; Unknowns</h4><ul>")
                for u in art.unknowns:
                    parts.append(f"<li>{escape(u)}</li>")
                parts.append("</ul>")

            parts.append(
                '</div><div class="card"><h2>Prepare pitches</h2>'
                '<form method="post" action="/studio/pitch">'
                f'<input type="hidden" name="token" value="{token}">'
            )
            for pid, prof in catalog.items():
                parts.append(
                    f'<p><label><input type="checkbox" name="publisher_ids" value="{escape(pid)}"> '
                    f"{escape(prof.name)} — {escape(prof.desk)} ({escape(prof.submission_email or prof.portal_url or '')})</label></p>"
                )
            parts.append(
                '<p><label>Custom publisher / portal name (optional)<br><input type="text" name="custom_name" placeholder="e.g. Global News Desk"></label></p>'
                '<p><label>Custom contact email (optional)<br><input type="text" name="custom_email" placeholder="editor@portal.example"></label></p>'
                '<p><label>Custom portal URL (optional)<br><input type="url" name="custom_portal" placeholder="https://portal.example/submit"></label></p>'
                '<p><label>Editor note<br><input type="text" name="editor_note" placeholder="Why this fits your desk"></label></p>'
                "<p><button>Draft pitches →</button></p></form></div>"
            )

        if pitches:
            parts.append('<div class="card" id="pitches"><h2>Generated Publisher Pitches</h2>')
            for out_item in pitches:
                p = out_item.pitch
                parts.append(
                    '<div class="card">'
                    f"<h3>{escape(p.publisher_name)} ({escape(p.desk)})</h3>"
                    f'<p class="meta"><strong>Status:</strong> {escape(out_item.status)} | '
                    f"<strong>Subject:</strong> {escape(p.subject_line)} | "
                    f"<strong>Words:</strong> {p.word_count}</p>"
                    f"<p><strong>Hook:</strong> {escape(p.hook)}</p>"
                    f"<pre>{escape(p.pitch_body)}</pre>"
                    f'<p class="meta">Saved packet: {escape(out_item.packet_path or "in-memory")}</p>'
                    "</div>"
                )
            parts.append("</div>")

        return (
            '<!doctype html><html lang="en"><head><meta charset="utf-8">'
            '<meta name="viewport" content="width=device-width, initial-scale=1">'
            f"<title>Meridian Topic News Studio</title>{_BASE_STYLE}</head>"
            f"<body>{''.join(parts)}</body></html>"
        )


class App:
    def __init__(
        self,
        base_argv: Sequence[str],
        folder: Path,
        runner: Runner,
        *,
        studio: TopicStudio | None = None,
    ) -> None:
        self.base_argv = list(base_argv)
        self.folder = folder
        self.runner = runner
        self.studio = studio or TopicStudio(folder)
        self.token = secrets.token_urlsafe(24)  # only our own page may start a check
        self.job: Job | None = None
        self.thread: threading.Thread | None = None
        self._lock = threading.Lock()

    def start(self, url: str, text: str, max_claims: int) -> str | None:
        """Start a check, or say why not."""
        url, text = url.strip(), text.strip()
        if bool(url) == bool(text):
            return "Give a link or the article text, not both."
        if url and not url.lower().startswith(("http://", "https://")):
            return "The link must start with http:// or https://."
        if not 1 <= max_claims <= 5:
            return "Choose 1 to 5 claims."
        with self._lock:
            if self.job and not self.job.done:
                return "A check is already running."
            number = self.job.number + 1 if self.job else 1
            self.folder.mkdir(parents=True, exist_ok=True)
            report = self.folder / f"report-{secrets.token_hex(16)}.html"
            argv = [*self.base_argv, f"--max-claims={max_claims}", f"--report={report}"]
            if url:
                argv.append(f"--url={url}")
            else:
                article = report.with_suffix(".txt")
                article.write_text(text, encoding="utf-8")
                argv.append(f"--article={article}")
            job = Job(number, url or "pasted text")
            self.job = job
            self.thread = threading.Thread(target=self._run, args=(job, argv, report), daemon=True)
            self.thread.start()
        return None

    def _run(self, job: Job, argv: list[str], report: Path) -> None:
        try:
            self.runner(argv, job.log)  # type: ignore[arg-type]
        except BaseException as exc:  # argparse exits; the page must still finish
            job.log.write(f"\nThe check failed: {type(exc).__name__}\n")
        finally:
            job.report = report if report.exists() else None
            job.done = True

    def page(self, problem: str | None = None) -> str:
        job = self.job
        running = job is not None and not job.done
        body = [_header(studio=False)]
        if problem:
            body.append(f'<p class="bad">{escape(problem)}</p>')
        if not running:
            body.append(
                '<form method="post" action="/check">'
                f'<input type="hidden" name="token" value="{self.token}">'
                '<p><label>Link to the article<br><input type="url" name="url" placeholder="https://…"></label></p>'
                '<p><label>Or paste the article text<br><textarea name="text" rows="6"></textarea></label></p>'
                '<p><label>Claims to check <input type="number" name="max_claims" value="3" min="1" max="5"></label></p>'
                "<p><button>Check article →</button></p></form>"
            )
        if job:
            body.append(f"<h2>{'Checking' if running else 'Last check'}: {escape(job.source)}</h2>")
            if running:
                body.append("<p>This takes a few minutes. The page refreshes by itself.</p>")
            elif job.report:
                body.append('<p><a href="/report"><strong>Open the report</strong></a></p>')
            else:
                body.append('<p class="bad">No report was made. See the log below.</p>')
            body.append(f"<pre>{escape(job.log.text()) or 'Starting…'}</pre>")
        refresh = '<meta http-equiv="refresh" content="4; url=/">' if running else ""
        return (
            '<!doctype html><html lang="en"><head><meta charset="utf-8">'
            f'<meta name="viewport" content="width=device-width, initial-scale=1">{refresh}'
            f"<title>Claim check</title>{_BASE_STYLE}</head><body>{''.join(body)}</body></html>"
        )


def make_server(app: App, port: int) -> ThreadingHTTPServer:
    class Handler(BaseHTTPRequestHandler):
        timeout = 30

        def log_message(self, format: str, *args: Any) -> None:  # keep the console quiet
            return None

        def _local(self) -> bool:
            """Refuse other host names, so another website cannot reach this page by DNS tricks."""
            port = self.connection.getsockname()[1]
            return self.headers.get("Host") in (f"127.0.0.1:{port}", f"localhost:{port}")

        def _drain(self, length: int) -> None:
            """Read a bounded amount of an unaccepted request body to prevent TCP RST on Windows."""
            remaining = min(max(length, 0), MAX_DRAIN_BYTES)
            while remaining > 0:
                try:
                    chunk = self.rfile.read(min(remaining, 65_536))
                except OSError:
                    break
                if not chunk:
                    break
                remaining -= len(chunk)

        def _send(self, status: int, body: str, *, close: bool = False) -> None:
            data = body.encode("utf-8")
            self.send_response(status)
            self.send_header("Content-Type", "text/html; charset=utf-8")
            self.send_header("Content-Length", str(len(data)))
            if close:
                self.close_connection = True
                self.send_header("Connection", "close")
            # no scripts at all: everything shown comes from web pages or a model
            self.send_header(
                "Content-Security-Policy",
                "default-src 'none'; style-src 'unsafe-inline'; form-action 'self'; frame-ancestors 'none'; base-uri 'none'",
            )
            self.send_header("Cache-Control", "no-store")
            self.send_header("X-Content-Type-Options", "nosniff")
            self.send_header("Referrer-Policy", "no-referrer")
            self.end_headers()
            self.wfile.write(data)
            self.wfile.flush()

        def _redirect(self, location: str) -> None:
            self.send_response(303)
            self.send_header("Location", location)
            self.send_header("Content-Length", "0")
            self.end_headers()

        def do_GET(self) -> None:
            path = urlsplit(self.path).path
            if not self._local():
                self._send(403, "Forbidden", close=True)
            elif path == "/":
                self._send(200, app.page())
            elif path == "/studio":
                self._send(200, app.studio.page(app.token))
            elif path == "/report" and app.job and app.job.report:
                self._send(200, app.job.report.read_text(encoding="utf-8"))
            else:
                self._send(404, "Not found")

        def do_POST(self) -> None:
            path = urlsplit(self.path).path
            allowed_posts = (
                "/check",
                "/studio/discover",
                "/studio/summarize",
                "/studio/generate",
                "/studio/pitch",
            )
            try:
                length = int(self.headers.get("Content-Length", "0"))
            except ValueError:
                length = -1
            if not self._local() or path not in allowed_posts:
                self._drain(length)
                self._send(403, "Forbidden", close=True)
                return
            if not 0 < length <= MAX_BODY_BYTES:
                self._drain(length)
                body = (
                    app.studio.page(app.token, "The request was empty or too large.")
                    if path.startswith("/studio")
                    else app.page("The text is too long (or the form was empty).")
                )
                self._send(413, body, close=True)
                return
            form = parse_qs(self.rfile.read(length).decode("utf-8", errors="replace"))
            value = {key: values[0] for key, values in form.items()}
            token = value.get("token", "")
            if not token.isascii() or not secrets.compare_digest(token, app.token):
                self._send(403, "Forbidden")
                return

            if path == "/check":
                try:
                    claims = int(value.get("max_claims", "3"))
                except ValueError:
                    claims = 0
                problem = app.start(value.get("url", ""), value.get("text", ""), claims)
                if problem:
                    self._send(400, app.page(problem))
                    return
                self._redirect("/")
                return

            try:
                if path == "/studio/discover":
                    try:
                        max_pages = int(value.get("max_pages", "4"))
                    except ValueError:
                        max_pages = 0
                    problem = app.studio.discover(value.get("topic", ""), max_pages)
                elif path == "/studio/summarize":
                    problem = app.studio.summarize(value.get("article_id", ""))
                elif path == "/studio/generate":
                    try:
                        req_words = int(value.get("words", "200"))
                    except ValueError:
                        req_words = 200
                    problem = app.studio.generate(
                        form.get("selected", []),
                        value.get("genre", "news"),
                        value.get("angle", ""),
                        req_words,
                        mode=value.get("mode", "deep"),
                    )
                else:
                    problem = app.studio.pitch(
                        form.get("publisher_ids", []),
                        value.get("editor_note", ""),
                        value.get("custom_name", ""),
                        value.get("custom_email", ""),
                        value.get("custom_portal", ""),
                    )
            except Exception:
                problem = "Studio action failed. Check the server configuration and try again."

            if problem:
                self._send(400, app.studio.page(app.token, problem))
                return
            self._redirect("/studio")

    return ThreadingHTTPServer(("127.0.0.1", port), Handler)


def _run_analysis(argv: Sequence[str], out: TextIO) -> int:
    return analyze_article.main(argv, out=out)


def main(argv: Sequence[str] | None = None) -> int:
    load_dotenv()  # keys from a .env file, if there is one
    p = argparse.ArgumentParser(prog="web", description=(__doc__ or "").split("\n")[0])
    p.add_argument("--port", type=int, default=8000)
    p.add_argument("--reports", default="data/reports", help="where reports and pitches are saved")
    p.add_argument("--config", default=os.getenv("MERIDIAN_MODEL_CONFIG") or "config/models.yaml")
    p.add_argument("--tools-config", default="config/tools.yaml")
    p.add_argument("--publishers", default="config/publishers.yaml")
    p.add_argument("--provider", choices=["searxng", "tavily", "fixture"])
    p.add_argument("--tavily-topic", choices=["general", "news"])
    p.add_argument("--cache", help="folder that saves searches and pages and reuses them")
    args = p.parse_args(argv)
    base = [f"--config={args.config}"]
    for flag, value in (
        ("provider", args.provider),
        ("tavily-topic", args.tavily_topic),
        ("cache", args.cache),
    ):
        if value:
            base.append(f"--{flag}={value}")
    folder = Path(args.reports)
    studio = TopicStudio(
        folder,
        config_path=args.config,
        tools_config=args.tools_config,
        publishers_path=args.publishers,
        provider=args.provider,
        tavily_topic=args.tavily_topic,
        cache_dir=args.cache,
    )
    app = App(base, folder, _run_analysis, studio=studio)
    try:
        server = make_server(app, args.port)
    except OSError as exc:
        print(f"Cannot use port {args.port}: {exc}. Try --port 8001.", file=sys.stderr)
        return 2
    print(f"Open http://127.0.0.1:{args.port}  (Studio: http://127.0.0.1:{args.port}/studio)")
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        print("Stopped.")
    finally:
        server.server_close()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
