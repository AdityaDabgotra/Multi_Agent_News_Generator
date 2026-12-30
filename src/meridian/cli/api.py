"""JSON API behind the Next.js app. Only that app may call it.

    python -m meridian.cli.api --config config/models.openai.yaml --provider tavily \\
        --tavily-topic news --cache data/webcache

Put MERIDIAN_API_KEY (32+ random characters, the same value as in web/.env.local) in the
.env file in the project root. Next.js signs people in with Google. It then calls this server
with the shared key and the signed-in person's email, so each person gets a separate studio,
check and saved-files folder.
Nothing here is meant to be opened from a browser, so keep it on this computer.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import logging
import os
import secrets
import sys
import threading
import time
from collections.abc import Callable, Sequence
from dataclasses import dataclass, field
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any
from urllib.parse import parse_qs, urlsplit

from meridian.agents.a04_research import TIER_LABELS, SourceTierConfig, classify_source_tier
from meridian.cli import analyze_article
from meridian.cli.web import App, TopicStudio
from meridian.core import load_dotenv
from meridian.orchestration import QuickDraftResult, TopicNewsPackage

MAX_BODY_BYTES = 200_000
log = logging.getLogger("meridian.api")
MIN_KEY_CHARS = 32
SESSION_IDLE_SECONDS = 8 * 60 * 60
MAX_SESSIONS = 128
_GENRES = ("news", "explainer", "profile", "commentary", "verification_report")

# (folder of one person) -> that person's studio and article check
SessionFactory = Callable[[Path], "tuple[TopicStudio, App]"]


@dataclass
class Task:
    kind: str
    started: float = field(default_factory=time.time)
    state: str = "running"  # running | done | error
    error: str | None = None


@dataclass
class Session:
    studio: TopicStudio
    app: App
    task: Task | None = None
    tag: str = ""  # a short, non-reversible label for log lines
    lock: threading.Lock = field(default_factory=threading.Lock)
    last_access: float = field(default_factory=time.monotonic)


class SessionCapacityError(Exception):
    """The process has no free workspace slots."""


def _iso(value: Any) -> str | None:
    return value.isoformat() if value is not None else None


def article_json(item: Any, tier_config: SourceTierConfig | None = None) -> dict[str, Any]:
    tier = classify_source_tier(item.url or item.publisher, tier_config)
    return {
        "id": str(item.article_id),
        "title": item.title,
        "url": item.url,
        "publisher": item.publisher,
        "author": item.author,
        "publishedAt": _iso(item.published_at),
        "chars": len(item.full_text),
        "summary": item.summary,
        "keyPoints": list(item.key_points),
        "sourceTier": tier,
        "tierLabel": TIER_LABELS[tier],
    }


def quick_draft_json(qd: QuickDraftResult | None) -> dict[str, Any] | None:
    if qd is None:
        return None
    if qd.refused:
        return {
            "mode": "quick",
            "refused": True,
            "refusalReason": qd.refusal_reason,
            "modelId": qd.model_id,
            "modelCalls": qd.model_calls,
            "totalAttempts": qd.total_attempts,
            "targetWords": qd.target_words,
            "durationSeconds": qd.duration_seconds,
            "stageSeconds": qd.stage_seconds,
            "warnings": list(qd.warnings),
        }
    return {
        "mode": "quick",
        "refused": False,
        "headline": qd.headline,
        "genre": qd.genre,
        "angle": qd.angle,
        "paragraphs": list(qd.paragraphs),
        "sources": [
            {
                "number": s.number,
                "id": str(s.article_id),
                "title": s.title,
                "url": s.url,
                "publisher": s.publisher,
                "author": s.author,
                "publishedAt": _iso(s.published_at),
                "sourceTier": s.source_tier,
                "tierLabel": s.tier_label,
                "charsSent": s.chars_sent,
                "charsTotal": s.chars_total,
            }
            for s in qd.sources
        ],
        "checkItems": [
            {
                "kind": c.kind,
                "severity": c.severity,
                "location": c.location,
                "category": c.category,
                "statement": c.statement,
                "issue": c.issue,
                "correction": c.correction,
                "citedSources": list(c.cited_sources),
            }
            for c in qd.check_items
        ],
        "wordCount": qd.word_count,
        "initialWordCount": qd.initial_word_count,
        "targetWords": qd.target_words,
        "modelId": qd.model_id,
        "checkerModelId": qd.checker_model_id,
        "checkerFallbackUsed": qd.checker_fallback_used,
        "modelCalls": qd.model_calls,
        "totalAttempts": qd.total_attempts,
        "expanded": qd.expanded,
        "expansionAttempted": qd.expansion_attempted,
        "expansionReason": qd.expansion_reason,
        "missingFacts": list(qd.missing_facts),
        "durationSeconds": qd.duration_seconds,
        "stageSeconds": qd.stage_seconds,
        "warnings": list(qd.warnings),
    }


def package_json(package: TopicNewsPackage | None) -> dict[str, Any] | None:
    if package is None:
        return None
    editorial = package.editorial
    if editorial.refused or editorial.gate is None:
        return {
            "refused": True,
            "refusalReason": editorial.refusal_reason,
            "warnings": list(package.warnings),
        }
    gate = editorial.gate
    article = gate.article
    ledger = []
    for entry in package.ledger:
        ledger.append(
            {
                "claim": entry.claim.text,
                "label": entry.verification.label.value,
                "sources": [
                    {
                        "publisher": e.publisher,
                        "url": e.url,
                        "stance": e.stance.value,
                        "quote": " ".join(e.excerpt.split()),
                        "origin": e.article_id == entry.claim.article_id,
                    }
                    for e in entry.evidence
                ],
            }
        )
    return {
        "refused": False,
        "headline": article.headline,
        "genre": article.genre,
        "status": article.status,
        "decision": gate.decision,
        "revisions": editorial.revisions,
        "sentences": [{"text": s.text, "kind": s.kind} for s in article.sentences],
        "unknowns": list(article.unknowns),
        "ledger": ledger,
        "warnings": list(package.warnings),
    }


def pitch_json(outcome: Any) -> dict[str, Any]:
    pitch = outcome.pitch
    return {
        "publisher": pitch.publisher_name,
        "desk": pitch.desk,
        "status": outcome.status,
        "subject": pitch.subject_line,
        "hook": pitch.hook,
        "body": pitch.pitch_body,
        "words": pitch.word_count,
        "email": pitch.submission_email,
        "portal": pitch.portal_url,
        "mailto": pitch.mailto_link,
        "detail": outcome.detail,
    }


def state_json(session: Session) -> dict[str, Any]:
    studio, task = session.studio, session.task
    tiers = studio.source_tiers()
    if studio.quick_draft is not None:
        selected_ids = [str(i) for i in studio.quick_draft.selected_article_ids]
    elif studio.package is not None:
        selected_ids = [str(i) for i in studio.package.selected_article_ids]
    else:
        selected_ids = []
    return {
        "topic": studio.topic,
        "message": studio.status_message,
        "mode": studio.last_mode,
        "articles": [article_json(i, tiers) for i in list(studio.discovered)],
        "discoveryWarnings": list(studio.discovery_warnings),
        "package": package_json(studio.package),
        "quickDraft": quick_draft_json(studio.quick_draft),
        "selectedIds": selected_ids,
        "pitches": [pitch_json(p) for p in list(studio.pitches)],
        "task": None
        if task is None
        else {
            "kind": task.kind,
            "state": task.state,
            "error": task.error,
            "seconds": int(time.time() - task.started),
        },
    }


def factcheck_json(app: App) -> dict[str, Any]:
    job = app.job
    if job is None:
        return {"status": "idle"}
    return {
        "status": "running" if not job.done else ("done" if job.report else "failed"),
        "source": job.source,
        "log": job.log.text()[-6000:],
        "hasReport": bool(job.report),
    }


class Api:
    def __init__(self, key: str, folder: Path, factory: SessionFactory) -> None:
        if len(key) < MIN_KEY_CHARS or not key.isascii() or not key.isprintable() or " " in key:
            raise ValueError("MERIDIAN_API_KEY requires 32+ printable ASCII characters, no spaces")
        self.key = key
        self.folder = folder
        self.factory = factory
        self._sessions: dict[str, Session] = {}
        self._lock = threading.Lock()

    def session(self, user: str) -> Session:
        digest = hashlib.sha256(user.lower().encode()).hexdigest()[:20]
        with self._lock:
            now = time.monotonic()
            for name, existing in list(self._sessions.items()):
                if now - existing.last_access < SESSION_IDLE_SECONDS:
                    continue
                if existing.task and existing.task.state == "running":
                    continue
                job = existing.app.job
                if job is None or job.done:
                    del self._sessions[name]
            if digest not in self._sessions:
                if len(self._sessions) >= MAX_SESSIONS:
                    raise SessionCapacityError
                studio, app = self.factory(self.folder / digest)
                self._sessions[digest] = Session(studio, app, tag=digest[:6])
            self._sessions[digest].last_access = now
            return self._sessions[digest]

    def start_task(self, session: Session, kind: str, work: Callable[[], str | None]) -> str | None:
        """Run ``work`` in the background. Returns why it could not start."""
        with session.lock:
            if session.task and session.task.state == "running":
                return "Another action is still running. Wait for it to finish."
            task = Task(kind)
            session.task = task

        log.info("[%s] %s started", session.tag, kind)

        def run() -> None:
            try:
                problem = work()
                task.error = problem
                task.state = "error" if problem else "done"
            except Exception as exc:
                log.error("[%s] %s raised %s", session.tag, kind, type(exc).__name__)
                task.error = "The action failed. Please try again or contact the operator."
                task.state = "error"
            took = time.time() - task.started
            if task.state == "error":
                log.warning("[%s] %s failed after %.0fs", session.tag, kind, took)
            else:
                log.info("[%s] %s done in %.0fs", session.tag, kind, took)

        threading.Thread(target=run, daemon=True).start()
        return None

    def handle(
        self, session: Session, method: str, path: str, body: dict[str, Any]
    ) -> tuple[int, Any]:
        studio = session.studio
        if method == "GET":
            if path == "/api/state":
                return 200, state_json(session)
            if path == "/api/publishers":
                return 200, [
                    {
                        "id": pid,
                        "name": prof.name,
                        "desk": prof.desk,
                        "contact": prof.submission_email or prof.portal_url or "",
                    }
                    for pid, prof in studio.publishers().items()
                ]
            if path == "/api/article":
                wanted = str(body.get("id", ""))
                item = next((i for i in studio.discovered if str(i.article_id) == wanted), None)
                if item is None:
                    return 404, {"error": "Article not found."}
                return 200, {"id": wanted, "text": item.full_text}
            if path == "/api/factcheck":
                return 200, factcheck_json(session.app)
            if path == "/api/factcheck/report":
                job = session.app.job
                if job is None or job.report is None:
                    return 404, {"error": "No report."}
                return 200, {"html": job.report.read_text(encoding="utf-8")}
            return 404, {"error": "Not found."}

        text_fields = (
            "topic", "id", "genre", "angle", "mode", "note", "customName", "customEmail",
            "customPortal", "url", "text",
        )
        if any(not isinstance(body.get(k, ""), str) for k in text_fields):
            return 400, {"error": "Expected text fields."}

        if path == "/api/discover":
            topic = body.get("topic", "")
            pages = body.get("maxPages", 4)
            if not isinstance(pages, int) or isinstance(pages, bool) or not 1 <= pages <= 10:
                return 400, {"error": "Choose 1 to 10 articles."}
            problem = self.start_task(session, "discover", lambda: studio.discover(topic, pages))
        elif path == "/api/summarize":
            article_id = str(body.get("id", ""))
            problem = self.start_task(session, "summarize", lambda: studio.summarize(article_id))
        elif path == "/api/generate":
            selected = body.get("selected", [])
            genre = str(body.get("genre", "news"))
            angle = str(body.get("angle", ""))[:300]
            mode = str(body.get("mode", "deep"))
            raw_words = body.get("words", 200)
            words = (
                min(1000, max(50, raw_words))
                if isinstance(raw_words, int) and not isinstance(raw_words, bool)
                else 200
            )
            if (
                not isinstance(selected, list)
                or not 1 <= len(selected) <= 10
                or not all(isinstance(s, str) and len(s) <= 45 for s in selected)
            ):
                return 400, {"error": "Invalid selection."}
            if genre not in _GENRES:
                return 400, {"error": "Unsupported genre."}
            if mode not in ("quick", "deep"):
                return 400, {"error": "Unsupported mode."}
            problem = self.start_task(
                session,
                "generate",
                lambda: studio.generate(selected, genre, angle, words, mode=mode),
            )
        elif path == "/api/pitch":
            ids = body.get("publisherIds", [])
            catalog = studio.publishers()
            if (
                not isinstance(ids, list)
                or len(ids) > len(catalog)
                or not all(isinstance(s, str) and s in catalog for s in ids)
                or len(set(ids)) != len(ids)
            ):
                return 400, {"error": "Invalid publishers."}
            note, name, email, portal = (
                str(body.get(k, ""))[:400]
                for k in ("note", "customName", "customEmail", "customPortal")
            )
            problem = self.start_task(
                session, "pitch", lambda: studio.pitch(ids, note, name, email, portal)
            )
        elif path == "/api/factcheck":
            claims = body.get("maxClaims", 3)
            if not isinstance(claims, int) or isinstance(claims, bool):
                return 400, {"error": "Choose 1 to 5 claims."}
            problem = session.app.start(str(body.get("url", "")), str(body.get("text", "")), claims)
        else:
            return 404, {"error": "Not found."}
        return (
            (409 if problem and "running" in problem else 400, {"error": problem})
            if problem
            else (202, {"ok": True})
        )


def make_api_server(api: Api, port: int) -> ThreadingHTTPServer:
    class Handler(BaseHTTPRequestHandler):
        timeout = 30  # seconds a client may stall on a read; a stuck request frees its thread

        def log_message(self, format: str, *args: Any) -> None:
            return None

        def _reply(self, status: int, payload: Any) -> None:
            if self.command == "POST" or status >= 400:  # not the page's constant polling
                log.info("%s %s -> %s", self.command, urlsplit(self.path).path, status)
            data = json.dumps(payload).encode("utf-8")
            self.send_response(status)
            self.send_header("Content-Type", "application/json; charset=utf-8")
            self.send_header("Content-Length", str(len(data)))
            self.send_header("Cache-Control", "no-store")
            self.send_header("X-Content-Type-Options", "nosniff")
            self.end_headers()
            self.wfile.write(data)

        def _drain(self, length: int) -> None:
            remaining = min(max(length, 0), 1_048_576)
            while remaining > 0:
                chunk = self.rfile.read(min(remaining, 65_536))
                if not chunk:
                    break
                remaining -= len(chunk)

        def _run(self, method: str) -> None:
            port_here = self.connection.getsockname()[1]
            length = 0
            if method == "POST":
                try:
                    length = int(self.headers.get("Content-Length", "0"))
                except ValueError:
                    length = -1
            if self.headers.get("Host") not in (f"127.0.0.1:{port_here}", f"localhost:{port_here}"):
                self._drain(length)
                self._reply(403, {"error": "Forbidden"})
                return
            supplied_key = self.headers.get("X-Meridian-Key", "")
            if not supplied_key.isascii() or not secrets.compare_digest(supplied_key, api.key):
                self._drain(length)
                self._reply(401, {"error": "Unauthorized"})
                return
            user = self.headers.get("X-Meridian-User", "").strip()
            if not user or len(user) > 254 or not user.isascii() or not user.isprintable():
                self._drain(length)
                self._reply(400, {"error": "Missing user"})
                return
            if self.headers.get("Transfer-Encoding") or len(
                self.headers.get_all("Content-Length", [])
            ) > 1:
                self._reply(400, {"error": "Unsupported request framing."})
                return
            parts = urlsplit(self.path)
            body: dict[str, Any] = {k: v[0] for k, v in parse_qs(parts.query).items()}
            if method == "POST":
                if not 0 < length <= MAX_BODY_BYTES:
                    self._drain(length)
                    self._reply(413, {"error": "The request was empty or too large."})
                    return
                try:
                    raw = self.rfile.read(length)
                    if len(raw) != length:
                        raise ValueError("Incomplete request")
                    parsed = json.loads(raw.decode("utf-8"))
                    # Reject non-finite numbers and isolated surrogate escapes before file I/O.
                    json.dumps(parsed, ensure_ascii=False, allow_nan=False).encode("utf-8")
                except (ValueError, RecursionError):
                    self._reply(400, {"error": "Invalid JSON."})
                    return
                if not isinstance(parsed, dict):
                    self._reply(400, {"error": "Invalid JSON."})
                    return
                body = parsed
            try:
                status, payload = api.handle(api.session(user), method, parts.path, body)
            except SessionCapacityError:
                status, payload = 503, {"error": "All workspaces are busy. Try again later."}
            except Exception as exc:
                log.error("API request failed (%s)", type(exc).__name__)
                status, payload = 500, {"error": "The request could not be completed."}
            self._reply(status, payload)

        def do_GET(self) -> None:
            self._run("GET")

        def do_POST(self) -> None:
            self._run("POST")

    return ThreadingHTTPServer(("127.0.0.1", port), Handler)


def _factory_from_args(args: argparse.Namespace) -> SessionFactory:
    base = [f"--config={args.config}", f"--tools-config={args.tools_config}"]
    for flag, value in (
        ("provider", args.provider),
        ("tavily-topic", args.tavily_topic),
    ):
        if value:
            base.append(f"--{flag}={value}")

    def runner(argv: Sequence[str], out: Any) -> int:
        return analyze_article.main(argv, out=out)

    def make(folder: Path) -> tuple[TopicStudio, App]:
        cache = str(Path(args.cache) / folder.name) if args.cache else None
        user_args = [*base, f"--cache={cache}"] if cache else base
        studio = TopicStudio(
            folder,
            config_path=args.config,
            tools_config=args.tools_config,
            publishers_path=args.publishers,
            provider=args.provider,
            tavily_topic=args.tavily_topic,
            cache_dir=cache,
        )
        return studio, App(user_args, folder, runner, studio=studio)

    return make


def main(argv: Sequence[str] | None = None) -> int:
    load_dotenv()  # keys from a .env file, if there is one
    p = argparse.ArgumentParser(prog="api", description=(__doc__ or "").split("\n")[0])
    p.add_argument("--port", type=int, default=8001)
    p.add_argument("--reports", default="data/reports", help="where each person's files are saved")
    p.add_argument("--config", default=os.getenv("MERIDIAN_MODEL_CONFIG") or "config/models.yaml")
    p.add_argument("--tools-config", default="config/tools.yaml")
    p.add_argument("--publishers", default="config/publishers.yaml")
    p.add_argument("--provider", choices=["searxng", "tavily", "fixture"])
    p.add_argument("--tavily-topic", choices=["general", "news"])
    p.add_argument("--cache", help="folder that saves searches and pages and reuses them")
    args = p.parse_args(argv)
    logging.basicConfig(
        level=logging.INFO, format="%(asctime)s  %(message)s", datefmt="%H:%M:%S", stream=sys.stderr
    )
    key = os.environ.get("MERIDIAN_API_KEY", "")
    # HTTPX's INFO logs include full URLs and search parameters.
    logging.getLogger("httpx").setLevel(logging.WARNING)
    print(f"Model configuration: {args.config}")
    try:
        api = Api(key, Path(args.reports), _factory_from_args(args))
        server = make_api_server(api, args.port)
    except ValueError as exc:
        print(f"{exc}. Set it the same here and in web/.env.local.", file=sys.stderr)
        return 2
    except OSError as exc:
        print(f"Cannot use port {args.port}: {exc}. Try --port 8002.", file=sys.stderr)
        return 2
    print(f"Meridian API on http://127.0.0.1:{args.port} (for the Next.js app only)")
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        print("Stopped.")
    finally:
        server.server_close()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
