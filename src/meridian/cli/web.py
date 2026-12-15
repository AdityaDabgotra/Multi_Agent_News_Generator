# ruff: noqa: E501
"""A local web page for checking an article: paste a link or text, watch it run, read the report.

    python -m meridian.cli.web --config config/models.gemini.yaml --provider tavily \\
        --tavily-topic news --cache data/webcache

Then open the printed address. It is a demo for ONE user on this computer: it listens on 127.0.0.1
only, runs one check at a time, and every check spends search credits and model quota.
"""

from __future__ import annotations

import argparse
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

from meridian.cli import analyze_article

MAX_BODY_BYTES = 200_000
MAX_DRAIN_BYTES = 1_048_576  # drain bounded rejected bodies so Windows clients read 403/413 cleanly
# runs one check: (arguments of analyze_article, where to write progress) -> exit code
Runner = Callable[[Sequence[str], TextIO], int]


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


class App:
    def __init__(self, base_argv: Sequence[str], folder: Path, runner: Runner) -> None:
        self.base_argv = list(base_argv)
        self.folder = folder
        self.runner = runner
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
            report = self.folder / f"report-{secrets.token_hex(4)}.html"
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
        body = ["<h1>Check an article</h1>"]
        if problem:
            body.append(f'<p class="bad">{escape(problem)}</p>')
        if not running:
            body.append(
                '<form method="post" action="/check">'
                f'<input type="hidden" name="token" value="{self.token}">'
                '<p><label>Link to the article<br><input type="url" name="url" placeholder="https://…"></label></p>'
                '<p><label>or paste its text<br><textarea name="text" rows="6"></textarea></label></p>'
                '<p><label>Claims to check <input type="number" name="max_claims" value="3" min="1" max="5"></label></p>'
                "<p><button>Check</button></p></form>"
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
            "<title>Claim check</title><style>:root{color-scheme:light dark}"
            "body{margin:0 auto;max-width:46rem;padding:1.5rem;font:16px/1.55 system-ui,sans-serif}"
            "input[type=url],textarea{width:100%;box-sizing:border-box;font:inherit;padding:.4rem}"
            "button{font:inherit;padding:.4rem 1.2rem}pre{white-space:pre-wrap;overflow-wrap:anywhere;font-size:.85rem}"
            f".bad{{color:#c62828}}</style></head><body>{''.join(body)}</body></html>"
        )


def make_server(app: App, port: int) -> ThreadingHTTPServer:
    class Handler(BaseHTTPRequestHandler):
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
                "default-src 'none'; style-src 'unsafe-inline'; form-action 'self'",
            )
            self.send_header("X-Content-Type-Options", "nosniff")
            self.send_header("Referrer-Policy", "no-referrer")
            self.end_headers()
            self.wfile.write(data)
            self.wfile.flush()

        def do_GET(self) -> None:
            path = urlsplit(self.path).path
            if not self._local():
                self._send(403, "Forbidden", close=True)
            elif path == "/":
                self._send(200, app.page())
            elif path == "/report" and app.job and app.job.report:
                self._send(200, app.job.report.read_text(encoding="utf-8"))
            else:
                self._send(404, "Not found")

        def do_POST(self) -> None:
            try:
                length = int(self.headers.get("Content-Length", "0"))
            except ValueError:
                length = -1
            if not self._local() or urlsplit(self.path).path != "/check":
                self._drain(length)
                self._send(403, "Forbidden", close=True)
                return
            if not 0 < length <= MAX_BODY_BYTES:
                self._drain(length)
                self._send(
                    413,
                    app.page("The text is too long (or the form was empty)."),
                    close=True,
                )
                return
            form = parse_qs(self.rfile.read(length).decode("utf-8", errors="replace"))
            value = {key: values[0] for key, values in form.items()}
            if not secrets.compare_digest(value.get("token", ""), app.token):
                self._send(403, "Forbidden")
                return
            try:
                claims = int(value.get("max_claims", "3"))
            except ValueError:
                claims = 0
            problem = app.start(value.get("url", ""), value.get("text", ""), claims)
            if problem:
                self._send(400, app.page(problem))
                return
            self.send_response(303)
            self.send_header("Location", "/")
            self.send_header("Content-Length", "0")
            self.end_headers()

    return ThreadingHTTPServer(("127.0.0.1", port), Handler)


def _run_analysis(argv: Sequence[str], out: TextIO) -> int:
    return analyze_article.main(argv, out=out)


def main(argv: Sequence[str] | None = None) -> int:
    p = argparse.ArgumentParser(prog="web", description=(__doc__ or "").split("\n")[0])
    p.add_argument("--port", type=int, default=8000)
    p.add_argument("--reports", default="data/reports", help="where reports are saved")
    p.add_argument("--config", default="config/models.yaml")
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
    app = App(base, Path(args.reports), _run_analysis)
    try:
        server = make_server(app, args.port)
    except OSError as exc:
        print(f"Cannot use port {args.port}: {exc}. Try --port 8001.", file=sys.stderr)
        return 2
    print(f"Open http://127.0.0.1:{args.port}  (Ctrl+C to stop)")
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        print("Stopped.")
    finally:
        server.server_close()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
