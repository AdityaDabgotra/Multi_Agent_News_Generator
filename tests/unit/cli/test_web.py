"""The local web page, over a real socket with a fake check behind it. SYNTHETIC data."""

import threading
from collections.abc import Iterator, Sequence
from pathlib import Path
from typing import Any, TextIO

import httpx
import pytest

from meridian.cli.web import App, make_server

HOSTILE = "<script>alert(1)</script>"


class Check:
    def __init__(self) -> None:
        self.calls: list[list[str]] = []
        self.release = threading.Event()
        self.release.set()
        self.error: BaseException | None = None

    def __call__(self, argv: Sequence[str], out: TextIO) -> int:
        self.calls.append(list(argv))
        print(f"progress {HOSTILE}", file=out)
        self.release.wait(5)
        if self.error:
            raise self.error
        report = next(a.split("=", 1)[1] for a in argv if a.startswith("--report="))
        Path(report).write_text("<p>the report</p>", encoding="utf-8")
        return 0


@pytest.fixture
def site(tmp_path: Path) -> Iterator[tuple[httpx.Client, App, Check]]:
    check = Check()
    app = App(["--config=c.yaml"], tmp_path / "reports", check)
    server = make_server(app, 0)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    url = f"http://127.0.0.1:{server.server_address[1]}"
    with httpx.Client(base_url=url, trust_env=False) as client:
        yield client, app, check
    check.release.set()
    server.shutdown()
    server.server_close()


def submit(client: httpx.Client, app: App, **fields: Any) -> httpx.Response:
    return client.post("/check", data={"token": app.token, "max_claims": "2", **fields})


def finish(app: App) -> None:
    assert app.thread is not None
    app.thread.join(5)


def test_a_link_is_checked_and_the_report_shown(site: tuple[httpx.Client, App, Check]) -> None:
    client, app, check = site
    assert "Link to the article" in client.get("/").text
    assert client.get("/report").status_code == 404
    assert submit(client, app, url="https://a.example/story").status_code == 303
    finish(app)
    page = client.get("/")
    assert "Open the report" in page.text and "refresh" not in page.text
    assert HOSTILE not in page.text and "&lt;script&gt;" in page.text
    assert "default-src 'none'" in page.headers["content-security-policy"]
    assert "frame-ancestors 'none'" in page.headers["content-security-policy"]
    assert page.headers["cache-control"] == "no-store"
    assert client.get("/report").text == "<p>the report</p>"
    argv = check.calls[0]
    assert argv[:2] == ["--config=c.yaml", "--max-claims=2"]
    assert argv[-1] == "--url=https://a.example/story"


def test_pasted_text_becomes_an_article_file(site: tuple[httpx.Client, App, Check]) -> None:
    client, app, check = site
    submit(client, app, text="--url=https://evil.example is just text ü")
    finish(app)
    article = check.calls[0][-1]
    assert article.startswith("--article=")
    saved = Path(article.split("=", 1)[1]).read_text(encoding="utf-8")
    assert saved == "--url=https://evil.example is just text ü"


def test_only_one_check_runs_at_a_time(site: tuple[httpx.Client, App, Check]) -> None:
    client, app, check = site
    check.release.clear()
    submit(client, app, url="https://a.example/1")
    running = client.get("/")
    assert 'http-equiv="refresh"' in running.text and "<form" not in running.text
    assert submit(client, app, url="https://a.example/2").status_code == 400
    check.release.set()
    finish(app)
    assert len(check.calls) == 1


@pytest.mark.parametrize(
    "fields",
    [
        {},
        {"url": "https://a.example", "text": "both"},
        {"url": "file:///etc/passwd"},
        {"url": "https://a.example", "max_claims": "50"},
        {"url": "https://a.example", "max_claims": "many"},
    ],
)
def test_bad_input_starts_nothing(
    site: tuple[httpx.Client, App, Check], fields: dict[str, str]
) -> None:
    client, app, check = site
    assert submit(client, app, **fields).status_code == 400
    assert not check.calls


def test_other_sites_cannot_start_a_check(site: tuple[httpx.Client, App, Check]) -> None:
    client, app, check = site
    forged = client.post("/check", data={"token": "guess", "url": "https://a.example"})
    assert forged.status_code == 403
    rebound = client.post(
        "/check",
        data={"token": app.token, "url": "https://a.example"},
        headers={"Host": "attacker.example"},
    )
    assert rebound.status_code == 403
    assert client.get("/", headers={"Host": "attacker.example"}).status_code == 403
    oversized = submit(client, app, text="x" * 300_000)
    assert oversized.status_code == 413
    assert "too long" in oversized.text
    assert not check.calls


@pytest.mark.parametrize("error", [RuntimeError("secret"), SystemExit(2)])
def test_a_crashed_check_still_ends(
    site: tuple[httpx.Client, App, Check], error: BaseException
) -> None:
    client, app, check = site
    check.error = error
    submit(client, app, url="https://a.example")
    finish(app)
    page = client.get("/").text
    assert "No report was made" in page and type(error).__name__ in page and "secret" not in page


def test_topic_studio_discovers_summarizes_generates_and_pitches(tmp_path: Path) -> None:
    from datetime import UTC, datetime

    from meridian.agents.a04_research import FetchedDocument, SearchItem
    from meridian.cli.web import TopicStudio
    from meridian.evidence import build_snapshot
    from meridian.models import FakeAdapter, ModelRouter

    now = datetime(2026, 12, 16, 14, 0, tzinfo=UTC)

    class StudioSearch:
        async def search(
            self, query: str, *, max_results: int, date_to: object
        ) -> list[SearchItem]:
            return [
                SearchItem(
                    url="https://news.example/topic",
                    title="City Solar Grid Launches",
                    snippet="Solar.",
                    published_at=now,
                )
            ]

    class StudioFetch:
        async def fetch(self, url: str) -> FetchedDocument:
            text = (
                "By Jordan Lee\n\n"
                "The city utility launched a 120 megawatt solar microgrid on Wednesday. "
                "Local hospitals and transit lines will receive priority clean power."
            )
            snap, norm = build_snapshot(
                url=url,
                final_url=url,
                retrieved_at=now,
                text=text,
                extraction_method="trafilatura",
                extraction_quality=1.0,
                tool="test",
                title="City Solar Grid Launches",
                published_at=now,
            )
            return FetchedDocument(snapshot=snap, text=norm)

    studio = TopicStudio(
        tmp_path / "studio",
        search=StudioSearch(),
        fetch=StudioFetch(),
        router=ModelRouter({"p": FakeAdapter([])}, {}),
        deterministic_only=True,
    )
    app = App(["--config=c.yaml"], tmp_path / "studio", Check(), studio=studio)
    server = make_server(app, 0)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        base_url = f"http://127.0.0.1:{server.server_address[1]}"
        with httpx.Client(base_url=base_url, trust_env=False, follow_redirects=True) as client:
            r1 = client.post(
                "/studio/discover",
                data={"token": app.token, "topic": "City solar microgrid", "max_pages": "2"},
            )
            assert r1.status_code == 200
            assert "Jordan Lee" in r1.text and "2026-12-16" in r1.text
            assert "120 megawatt solar microgrid" in r1.text
            assert len(studio.discovered) == 1
            art_id = str(studio.discovered[0].article_id)

            r2 = client.post(
                "/studio/summarize",
                data={"token": app.token, "article_id": art_id},
            )
            assert r2.status_code == 200 and "Summary:" in r2.text

            r3 = client.post(
                "/studio/generate",
                data={
                    "token": app.token,
                    "selected": art_id,
                    "genre": "news",
                    "angle": "clean power",
                },
            )
            assert r3.status_code == 200 and "Final Polished News Article" in r3.text

            r4 = client.post(
                "/studio/pitch",
                data={
                    "token": app.token,
                    "publisher_ids": "meridian_wire",
                    "editor_note": "Strong regional story.",
                },
            )
            assert r4.status_code == 200 and "Generated Publisher Pitches" in r4.text
            assert "Meridian General News Wire" in r4.text
            assert (
                client.post("/studio/discover", data={"token": "bad", "topic": "x"}).status_code
                == 403
            )
    finally:
        server.shutdown()
        server.server_close()
