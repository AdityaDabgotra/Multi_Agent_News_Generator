# ruff: noqa: E501  (long literals in this test module)
"""The try_snapshot command-line tool (offline selftest, fake network for `get`)."""

from __future__ import annotations

import io
import re
from collections.abc import AsyncIterator
from datetime import UTC, datetime
from pathlib import Path

import httpx

from meridian.cli import try_snapshot
from meridian.core.clock import FixedClock
from meridian.tools.fetch_gateway import StaticResolver

CLOCK = FixedClock(datetime(2026, 12, 5, 12, 0, tzinfo=UTC))
RESOLVER = StaticResolver({"news.example": ["93.184.216.34"], "evil.example": ["10.0.0.5"]})


class Body(httpx.AsyncByteStream):
    def __init__(self, data: bytes) -> None:
        self.data = data

    async def __aiter__(self) -> AsyncIterator[bytes]:
        yield self.data


def handler(request: httpx.Request) -> httpx.Response:
    if request.url.path == "/report.pdf":
        return httpx.Response(
            200, headers={"content-type": "application/pdf"}, stream=Body(b"%PDF-1.7")
        )
    return httpx.Response(
        200,
        headers={"content-type": "text/html; charset=utf-8"},
        stream=Body(try_snapshot.SELFTEST_PAGE.encode("utf-8")),
    )


def run(argv: list[str], tmp: Path) -> tuple[int, str]:
    out = io.StringIO()
    code = (
        try_snapshot.main(
            [
                *argv,
                "--config",
                str(tmp / "none.yaml"),
                *(["--store-dir", str(tmp / "store")] if argv[0] in ("get", "verify") else []),
            ],
            out=out,
            resolver=StaticResolver(
                {"news.example": ["93.184.216.34"], "evil.example": ["10.0.0.5"]}
            ),
            transport=httpx.MockTransport(handler),
            clock=CLOCK,
        )
        if argv[0] != "selftest"
        else (try_snapshot.main(argv, out=out, clock=CLOCK), 0)[0]
    )
    return code, out.getvalue()


def snapshot_id(text: str) -> str:
    match = re.search(r"Snapshot id:\s+([0-9a-f-]{36})", text)
    assert match, text
    return match.group(1)


def test_selftest_passes_and_demonstrates_every_protection(tmp_path: Path) -> None:
    code, text = run(["selftest"], tmp_path)
    assert code == 0 and "selftest passed" in text and "FAIL" not in text
    for line in (
        "ok   main text kept",
        "ok   navigation, comments and footer removed",
        "ok   hidden text removed (hidden attribute, display:none, template)",
        "ok   quote located in the stored snapshot",
        "ok   storing the same page again reuses the snapshot",
        "ok   tampering with the stored file is detected",
    ):
        assert line in text


def test_get_fetches_extracts_and_stores(tmp_path: Path) -> None:
    code, text = run(["get", "https://news.example/story", "--no-robots"], tmp_path)
    assert (
        code == 0 and "Title:         Northern Reserve Bank raises rates by 25 basis points" in text
    )
    assert "Author:        Jane Reporter" in text and "Published:     2026-11-28" in text
    assert "Text SHA-256:" in text and "HIDDEN" not in text and "Start of text:" in text
    assert (
        list((tmp_path / "store" / "text").rglob("*.txt"))
        and (tmp_path / "store" / "meta").is_dir()
    )


def test_second_get_reuses_the_snapshot(tmp_path: Path) -> None:
    first = run(["get", "https://news.example/story", "--no-robots"], tmp_path)[1]
    code, second = run(["get", "https://news.example/story", "--no-robots"], tmp_path)
    assert (
        code == 0
        and snapshot_id(second) == snapshot_id(first)
        and "already stored, reused" in second
    )


def test_quote_checks_on_get(tmp_path: Path) -> None:
    code, text = run(
        [
            "get",
            "https://news.example/story",
            "--no-robots",
            "--quote",
            "The bank's governor told reporters",
        ],
        tmp_path,
    )
    assert code == 0 and "Quote found at characters" in text and "verbatim match" in text
    code, text = run(
        ["get", "https://news.example/story", "--no-robots", "--quote", "rates were cut"], tmp_path
    )
    assert code == 1 and "Quote NOT found" in text


def test_blocked_and_unsupported_pages_fail_cleanly_and_store_nothing(tmp_path: Path) -> None:
    code, text = run(["get", "https://evil.example/page", "--no-robots"], tmp_path)
    assert code == 1 and "Fetch failed: private_address" in text
    code, text = run(["get", "https://news.example/report.pdf", "--no-robots"], tmp_path)
    assert code == 1 and "Extraction failed: unsupported_content_type" in text
    assert not list((tmp_path / "store").rglob("*.txt"))


def test_verify_confirms_integrity_and_detects_tampering(tmp_path: Path) -> None:
    sid = snapshot_id(
        run(["get", "https://news.example/story", "--no-robots", "--store-raw"], tmp_path)[1]
    )
    code, text = run(["verify", sid], tmp_path)
    assert code == 0 and "Text intact" in text and "Raw bytes intact" in text
    code, text = run(["verify", sid, "--quote", "Inflation reached 4.1 percent"], tmp_path)
    assert code == 0 and "Quote found" in text
    blob = next((tmp_path / "store" / "text").rglob("*.txt"))
    blob.write_bytes(blob.read_bytes() + b" tampered")
    code, text = run(["verify", sid], tmp_path)
    assert code == 1 and "CORRUPT" in text


def test_verify_reports_unknown_and_invalid_ids(tmp_path: Path) -> None:
    code, text = run(["verify", "12345678-1234-5678-1234-567812345678"], tmp_path)
    assert code == 1 and "Not found" in text
    code, text = run(["verify", "not-a-uuid"], tmp_path)
    assert code == 2 and "Invalid input" in text


def test_broken_configuration_is_exit_code_2(tmp_path: Path) -> None:
    config = tmp_path / "tools.yaml"
    config.write_text("snapshots:\n  dir: x\nfetch:\n  respect_robots: false\n", encoding="utf-8")
    out = io.StringIO()
    code = try_snapshot.main(
        ["get", "https://news.example/story", "--config", str(config), "--store-dir", str(tmp_path / "s")],
        out=out, resolver=RESOLVER, transport=httpx.MockTransport(handler), clock=CLOCK,
    )  # fmt: skip
    assert code == 2 and "Configuration problem" in out.getvalue()


def test_a_missing_quote_shows_the_closest_match_and_where_it_differs(tmp_path: Path) -> None:
    code, text = run(
        [
            "get",
            "https://news.example/story",
            "--no-robots",
            "--quote",
            "raised its benchmark interest rate by 30 basis points on Tuesday",
        ],
        tmp_path,
    )
    assert code == 1 and "Quote NOT found" in text
    assert "Closest match: 10 of 11 quote words occur together" in text
    assert "Differences between the stored text and your quote:" in text
    assert "25 basis point" in text and "30 basis point" in text


def test_a_spacing_difference_is_pinpointed(tmp_path: Path) -> None:
    code, text = run(
        [
            "get",
            "https://news.example/story",
            "--no-robots",
            "--quote",
            "The bank 's governor told reporters",
        ],
        tmp_path,
    )
    assert code == 1 and "Closest match: 6 of 6 quote words" in text and "bank 's" in text


def test_a_quote_from_elsewhere_explains_possible_extraction_loss(tmp_path: Path) -> None:
    code, text = run(
        ["get", "https://news.example/story", "--no-robots", "--quote", "zebra giraffe antelope"],
        tmp_path,
    )
    assert (
        code == 1
        and "No word of the quote occurs in the stored text" in text
        and "dropped by extraction" in text
    )


def test_get_prints_the_stored_file_path_and_debug_shows_the_headline_decisions(
    tmp_path: Path,
) -> None:
    code, text = run(["get", "https://news.example/story", "--no-robots", "--debug"], tmp_path)
    assert code == 0
    path = Path(re.search(r"Stored file:\s+(.+)", text).group(1).strip())  # type: ignore[union-attr]
    assert path.is_file() and path.read_text(encoding="utf-8").startswith(
        "Northern Reserve Bank raises rates"
    )
    assert "Extraction diagnostics:" in text and "headline: 1 visible <h1> element(s)" in text
    assert "already at the top of the extracted text" in text
    _, quiet = run(["get", "https://news.example/story", "--no-robots"], tmp_path)
    assert "Extraction diagnostics:" not in quiet


def test_verify_also_explains_a_missing_quote(tmp_path: Path) -> None:
    sid = snapshot_id(run(["get", "https://news.example/story", "--no-robots"], tmp_path)[1])
    code, text = run(
        ["verify", sid, "--quote", "Inflation reached 9.9 percent in October"], tmp_path
    )
    assert code == 1 and "Closest match:" in text and "9.9" in text
