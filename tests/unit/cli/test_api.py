"""The JSON API for the Next.js app, over a real socket. SYNTHETIC data."""

import threading
import time
from collections.abc import Iterator
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import httpx
import pytest

from meridian.agents.a04_research import FetchedDocument, SearchItem
from meridian.cli.api import Api, SessionCapacityError, make_api_server
from meridian.cli.web import App, TopicStudio
from meridian.evidence import build_snapshot
from meridian.models import FakeAdapter, ModelRouter

KEY = "k" * 40
NOW = datetime(2026, 12, 16, 14, 0, tzinfo=UTC)
TEXT = (
    "By Jordan Lee\n\n"
    "The city utility launched a 120 megawatt solar microgrid on Wednesday. "
    "Local hospitals and transit lines will receive priority clean power."
)


class Search:
    async def search(self, query: str, *, max_results: int, date_to: object) -> list[SearchItem]:
        return [
            SearchItem(
                url="https://news.example/topic",
                title="City Solar Grid Launches",
                snippet="Solar.",
                published_at=NOW,
            )
        ]


class Fetch:
    async def fetch(self, url: str) -> FetchedDocument:
        snap, norm = build_snapshot(
            url=url,
            final_url=url,
            retrieved_at=NOW,
            text=TEXT,
            extraction_method="trafilatura",
            extraction_quality=1.0,
            tool="test",
            title="City Solar Grid Launches",
            published_at=NOW,
        )
        return FetchedDocument(snapshot=snap, text=norm)


def make(folder: Path) -> tuple[TopicStudio, App]:
    studio = TopicStudio(
        folder,
        search=Search(),
        fetch=Fetch(),
        router=ModelRouter({"p": FakeAdapter([])}, {}),
        deterministic_only=True,
    )
    return studio, App(["--config=c.yaml"], folder, lambda argv, out: 0, studio=studio)


@pytest.fixture
def site(tmp_path: Path) -> Iterator[httpx.Client]:
    server = make_api_server(Api(KEY, tmp_path, make), 0)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    url = f"http://127.0.0.1:{server.server_address[1]}"
    with httpx.Client(base_url=url, trust_env=False) as client:
        yield client
    server.shutdown()
    server.server_close()


def who(email: str = "a@example.com", key: str = KEY) -> dict[str, str]:
    return {"X-Meridian-Key": key, "X-Meridian-User": email}


def wait_done(client: httpx.Client, headers: dict[str, str]) -> dict[str, Any]:
    for _ in range(100):
        state: dict[str, Any] = client.get("/api/state", headers=headers).json()
        if state["task"] is None or state["task"]["state"] != "running":
            return state
        time.sleep(0.05)
    raise AssertionError("the task did not finish")


def test_a_short_key_is_refused(tmp_path: Path) -> None:
    with pytest.raises(ValueError):
        Api("short", tmp_path, make)


def test_only_the_next_app_with_the_right_key_gets_in(site: httpx.Client) -> None:
    assert site.get("/api/state").status_code == 401
    assert site.get("/api/state", headers=who(key="x" * 40)).status_code == 401
    assert site.get("/api/state", headers={"X-Meridian-Key": KEY}).status_code == 400
    assert site.get("/api/state", headers=who()).status_code == 200
    wrong_host = {**who(), "Host": "evil.example"}
    assert site.get("/api/state", headers=wrong_host).status_code == 403


def test_the_studio_runs_end_to_end_and_each_person_has_their_own(site: httpx.Client) -> None:
    me = who()
    first = site.post("/api/discover", json={"topic": "City solar", "maxPages": 2}, headers=me)
    assert first.status_code == 202
    state = wait_done(site, me)
    assert state["task"]["state"] == "done"
    (article,) = state["articles"]
    assert article["author"] == "Jordan Lee" and article["publisher"] == "news.example"
    text = site.get("/api/article", params={"id": article["id"]}, headers=me).json()["text"]
    assert "120 megawatt" in text

    site.post("/api/summarize", json={"id": article["id"]}, headers=me)
    assert wait_done(site, me)["articles"][0]["summary"]

    site.post(
        "/api/generate",
        json={"selected": [article["id"]], "genre": "news", "angle": ""},
        headers=me,
    )
    package = wait_done(site, me)["package"]
    assert package["refused"] is False and package["headline"]
    assert package["ledger"][0]["sources"][0]["origin"] is True

    publishers = site.get("/api/publishers", headers=me).json()
    site.post(
        "/api/pitch",
        json={"publisherIds": [publishers[0]["id"]], "note": "Regional story."},
        headers=me,
    )
    pitches = wait_done(site, me)["pitches"]
    assert pitches and pitches[0]["body"]

    other = wait_done(site, who("b@example.com"))
    assert other["articles"] == [] and other["package"] is None


def test_bad_requests_start_nothing(site: httpx.Client) -> None:
    me = who()
    assert site.post("/api/generate", json={"selected": "x"}, headers=me).status_code == 400
    assert (
        site.post("/api/generate", json={"selected": [], "genre": "poem"}, headers=me).status_code
        == 400
    )
    assert (
        site.post("/api/discover", json={"topic": "x", "maxPages": "3"}, headers=me).status_code
        == 400
    )
    assert site.post("/api/discover", content=b"not json", headers=me).status_code == 400
    site.post("/api/discover", json={"topic": "x"}, headers=me)  # too short: reported as an error
    assert wait_done(site, me)["task"]["error"]
    assert site.get("/api/nothing", headers=me).status_code == 404


def test_a_huge_topic_is_refused_before_any_search(site: httpx.Client) -> None:
    me = who()
    assert (
        site.post(
            "/api/discover", json={"topic": "x" * 5000, "maxPages": 2}, headers=me
        ).status_code
        == 202
    )
    state = wait_done(site, me)
    assert "too long" in state["task"]["error"] and state["articles"] == []


def test_a_stalled_client_does_not_hold_a_thread_forever() -> None:
    server = make_api_server(Api(KEY, Path("."), make), 0)
    try:
        assert 0 < server.RequestHandlerClass.timeout <= 60  # type: ignore[attr-defined]
    finally:
        server.server_close()


def test_a_custom_outlet_with_a_crafted_address_is_refused(site: httpx.Client) -> None:
    me = who()
    site.post("/api/discover", json={"topic": "City solar", "maxPages": 2}, headers=me)
    article = wait_done(site, me)["articles"][0]
    site.post("/api/generate", json={"selected": [article["id"]], "genre": "news"}, headers=me)
    wait_done(site, me)
    for field, value in (
        ("customEmail", "editor@ok.com?bcc=attacker@evil.com"),
        ("customEmail", "a@b.com\r\nBcc: x@y.z"),
        ("customPortal", "javascript:alert(1)"),
    ):
        body = {"publisherIds": [], "customName": "Desk", "customEmail": "", "customPortal": ""}
        body[field] = value
        site.post("/api/pitch", json=body, headers=me)
        state = wait_done(site, me)
        assert "not valid" in state["task"]["error"], (field, value)
        assert state["pitches"] == []
    ok = {
        "publisherIds": [],
        "customName": "Desk",
        "customEmail": "editor@portal.example",
        "customPortal": "https://portal.example/submit",
    }
    site.post("/api/pitch", json=ok, headers=me)
    assert wait_done(site, me)["pitches"]


def test_the_api_logs_what_it_receives_but_not_what_was_asked(
    site: httpx.Client, caplog: pytest.LogCaptureFixture
) -> None:
    me = who()
    with caplog.at_level("INFO", logger="meridian.api"):
        site.post("/api/discover", json={"topic": "private subject", "maxPages": 2}, headers=me)
        wait_done(site, me)
        site.get("/api/state", headers=me)  # polling is not logged
    lines = [r.getMessage() for r in caplog.records]
    assert any(line.endswith("POST /api/discover -> 202") for line in lines)
    assert any("discover started" in line for line in lines) and any(
        "discover done" in line for line in lines
    )
    assert not any("GET /api/state" in line for line in lines)
    assert not any("a@example.com" in line for line in lines)
    assert not any("private subject" in line for line in lines)


def test_invalid_inputs_do_not_launch_tasks(site: httpx.Client) -> None:
    me = who()
    for raw in (
        b'{"topic":null}',
        b'{"topic":"bad","maxPages":11}',
        b'{"topic":NaN}',
        b'{"topic":"\\ud800"}',
    ):
        assert site.post("/api/discover", content=raw, headers=me).status_code == 400
    pid = site.get("/api/publishers", headers=me).json()[0]["id"]
    response = site.post("/api/pitch", json={"publisherIds": [pid, pid]}, headers=me)
    assert response.status_code == 400
    assert wait_done(site, me)["task"] is None


def test_session_limit_reclaims_idle_workspaces_only(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr("meridian.cli.api.MAX_SESSIONS", 1)
    api = Api(KEY, tmp_path, make)
    session = api.session("a@example.org")
    assert api.session("A@example.org") is session
    with pytest.raises(SessionCapacityError):
        api.session("b@example.org")
    session.last_access -= 86_400
    assert api.session("b@example.org") is not session


def test_unexpected_errors_stay_private(
    site: httpx.Client, monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    def fail(*args: Any) -> None:
        raise RuntimeError("private provider response")

    monkeypatch.setattr(TopicStudio, "discover", fail)
    site.post("/api/discover", json={"topic": "City solar"}, headers=who())
    task = wait_done(site, who())["task"]
    assert task["state"] == "error" and "private provider response" not in task["error"]
    assert "private provider response" not in caplog.text
