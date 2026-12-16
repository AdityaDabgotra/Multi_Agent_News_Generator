"""Unit tests for topic_news CLI end to end with fake ports and mock Ollama. SYNTHETIC."""

from __future__ import annotations

import io
import json
from datetime import UTC, datetime
from pathlib import Path

import httpx

from meridian.agents.a04_research import FetchedDocument, SearchItem
from meridian.cli.topic_news import main
from meridian.evidence import build_snapshot

NOW = datetime(2026, 12, 16, 14, 0, tzinfo=UTC)
ROLE = '[{provider: local, model: "test-model", family: fam}]'
CONFIG = f"""
providers:
  local: {{kind: ollama, base_url: "http://localhost:11434"}}
roles:
  summarize_article: {ROLE}
  claim_extract:     {ROLE}
  write_news:        {ROLE}
  pitch_news:        {ROLE}
router: {{retry_base_delay_s: 0, retry_jitter_s: 0, retry_max_attempts: 1, max_repairs: 0}}
"""


def ollama(request: httpx.Request) -> httpx.Response:
    body = json.loads(request.content)
    sys_msg = body["messages"][0]["content"].lower()
    if "summarize" in sys_msg:
        content: dict[str, object] = {
            "summary": "Central bank raised rates by 25 basis points.",
            "key_points": ["Rate rose 25 bps."],
        }
    elif "factual claims" in sys_msg:
        quote = "The Northern Reserve Bank raised its benchmark policy rate by 25 basis points"
        content = {
            "claims": [
                {
                    "text": quote + " today.",
                    "original_quote": quote + " today.",
                    "claim_type": "event",
                    "check_worthiness": 0.9,
                    "verifiable": True,
                }
            ]
        }
    elif "write" in sys_msg:
        content = {"headline": "", "sentences": [], "unknowns": []}
    else:
        content = {
            "subject_line": "Pitch: Central Bank Rate Decision",
            "hook": "Verified update on rate hike.",
            "why_now": "Announced today.",
            "pitch_body": "Editors, please consider this verified news report on the 25 bps hike.",
            "key_facts": ["Rate raised by 25 bps."],
        }
    return httpx.Response(
        200,
        json={
            "model": "test-model",
            "message": {"role": "assistant", "content": json.dumps(content)},
            "prompt_eval_count": 10,
            "eval_count": 5,
        },
    )


class Search:
    async def search(self, query: str, *, max_results: int, date_to: object) -> list[SearchItem]:
        return [
            SearchItem(
                url="https://news.example/story",
                title="Rate Hike",
                snippet="25 bps.",
                published_at=NOW,
            )
        ]


class Fetch:
    async def fetch(self, url: str) -> FetchedDocument:
        text = (
            "By Priya Nair\n\n"
            "The Northern Reserve Bank raised its benchmark policy rate by 25 basis points today. "
            "Economists expect inflation to ease gradually over the coming two quarters."
        )
        snap, norm = build_snapshot(
            url=url,
            final_url=url,
            retrieved_at=NOW,
            text=text,
            extraction_method="trafilatura",
            extraction_quality=1.0,
            tool="test",
            title="Northern Reserve Bank Raises Policy Rate",
            published_at=NOW,
        )
        return FetchedDocument(snapshot=snap, text=norm)


def test_topic_news_cli_discovers_summarizes_generates_and_pitches(tmp_path: Path) -> None:
    cfg = tmp_path / "models.yaml"
    cfg.write_text(CONFIG, encoding="utf-8")
    out = io.StringIO()
    code = main(
        [
            "--topic",
            "Northern Reserve Bank rate",
            "--config",
            str(cfg),
            "--provider",
            "fixture",
            "--summarize",
            "--select",
            "1",
            "--pitch",
            "meridian_wire",
            "--pitch-dir",
            str(tmp_path / "pitches"),
            "--db",
            str(tmp_path / "case.db"),
        ],
        transport=httpx.MockTransport(ollama),
        search=Search(),
        fetch=Fetch(),
        out=out,
    )
    text = out.getvalue()
    assert code == 0, text
    assert "Author: Priya Nair" in text
    assert "2026-12-16" in text
    assert "Summary: Central bank raised rates by 25 basis points." in text
    assert "Final Polished Article" in text
    assert "Pitches Prepared (1)" in text
