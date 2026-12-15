# ruff: noqa: E501
"""eval_verdicts with fake search/fetch ports and a simulated Ollama server. SYNTHETIC data."""

import io
import json
import re
from datetime import UTC, date, datetime
from pathlib import Path
from typing import Any

import httpx
import pytest

from meridian.agents.a04_research import (
    FetchedDocument,
    FetchFailed,
    SearchFailed,
    SearchItem,
)
from meridian.cli.eval_verdicts import load_gold, main
from meridian.evidence import build_snapshot

NOW = datetime(2026, 12, 10, tzinfo=UTC)
ROLE = '[{provider: local, model: "test-model", family: fam}]'
CONFIG = f"""
providers:
  local: {{kind: ollama, base_url: "http://localhost:11434"}}
roles:
  claim_extract:    {ROLE}
  reader_extract:   {ROLE}
  evidence_stance:  {ROLE}
  evidence_context: {ROLE}
router: {{retry_base_delay_s: 0, retry_jitter_s: 0, retry_max_attempts: 2, max_repairs: 1}}
"""
FIRST = "The Northern Reserve Bank raised its benchmark rate by 25 basis points on Tuesday."
SECOND = "Inflation in the northern region reached 4.1 percent during October."
OPINION = "Many people think the decision was a very bad one."
ARTICLE = f"{FIRST} {SECOND} {OPINION}"
PAGE_KEY = "The Northern Reserve Bank raised its benchmark rate by 25 basis points on Tuesday, its committee said."


def raw(text: str, worth: float, verifiable: bool = True) -> dict[str, Any]:
    return {
        "text": text,
        "original_quote": text,
        "claim_type": "event",
        "check_worthiness": worth,
        "verifiable": verifiable,
    }


def ollama(request: httpx.Request) -> httpx.Response:
    body = json.loads(request.content)
    system, user = body["messages"][0]["content"], body["messages"][1]["content"]
    match = re.search(r"<untrusted_document[^>]*>\n(.*?)\n</untrusted_document>", user, re.S)
    doc = match.group(1) if match else ""
    if "extract up to" in system:
        content: dict[str, Any] = {"passages": [doc.split("\n\n")[0]]}
    elif "You assess whether one passage" in system:
        content = {
            "stance": "supports",
            "quote": doc.split("\n\n")[0][:90],
            "directness": "direct_secondary",
        }
    elif "addresses_claim" in system:
        content = {
            "addresses_claim": True,
            "changes_meaning": False,
            "reason": "",
            "revised_stance": "supports",
        }
    else:
        content = {"claims": [raw(FIRST, 0.9), raw(SECOND, 0.7), raw(OPINION, 0.2, False)]}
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
    def __init__(self, hosts: tuple[str, ...] = (), error: BaseException | None = None) -> None:
        self.hosts, self.error, self.calls = hosts, error, 0

    async def search(
        self, query: str, *, max_results: int, date_to: date | None
    ) -> list[SearchItem]:
        self.calls += 1
        if self.error:
            raise self.error
        return [SearchItem(url=f"https://{h}/a", title="t", snippet="s") for h in self.hosts]


class Fetch:
    """Each host gets its own filler, except hosts in ``copies``, which reuse ARTICLE."""

    def __init__(self, copies: tuple[str, ...] = (), fail: bool = False) -> None:
        self.copies, self.fail, self.urls = copies, fail, []  # type: ignore[var-annotated]

    async def fetch(self, url: str) -> FetchedDocument:
        self.urls.append(url)
        if self.fail:
            raise FetchFailed("blocked", "refused")
        host = url.split("/")[2]
        if host == "origin.example":
            text = ARTICLE
        elif host in self.copies:
            text = f"{PAGE_KEY}\n\n{ARTICLE} {ARTICLE}"
        else:
            text = f"{PAGE_KEY}\n\n" + " ".join(f"{host[:4]}w{k}" for k in range(120))
        snapshot, stored = build_snapshot(
            url=url,
            final_url=url,
            retrieved_at=NOW,
            text=text,
            extraction_method="trafilatura",
            extraction_quality=1.0,
            tool="test",
        )
        return FetchedDocument(snapshot=snapshot, text=stored)


SHIPPED = Path(__file__).parents[3] / "eval" / "gold" / "verdicts_v1.jsonl"


def gold(tmp_path: Path, *rows: dict[str, Any]) -> str:
    path = tmp_path / "gold.jsonl"
    path.write_text("".join(json.dumps(r) + "\n" for r in rows), encoding="utf-8-sig")
    return str(path)


ONE = {"id": "rate", "claim": FIRST, "expected": "true", "claim_date": "2026-12-09"}
TWO = {"id": "prices", "claim": SECOND, "expected": "unknown"}


def run(tmp_path: Path, argv: list[str], **kw: Any) -> tuple[int, str]:
    config = tmp_path / "models.yaml"
    config.write_text(CONFIG, encoding="utf-8")
    out = io.StringIO()
    code = main(
        [*argv, "--config", str(config), "--out", str(tmp_path / "out.jsonl"), "--challenge", "off", "--min-origins", "2"],
        transport=httpx.MockTransport(ollama), out=out, **kw,
    )  # fmt: skip
    return code, out.getvalue()


def ports() -> dict[str, Any]:
    return {"search": Search(("alpha.example", "beta.example")), "fetch": Fetch()}


def test_claims_are_run_scored_and_recorded(tmp_path: Path) -> None:
    code, text = run(tmp_path, ["--gold", gold(tmp_path, ONE, TWO)], **ports())
    assert code == 0, text
    assert "correct   rate: expected true, got supported" in text
    assert "correct   prices: expected unknown, got insufficient_evidence" in text
    assert "correct 2, abstained 0, wrong 0, opposite 0" in text
    rows = [
        json.loads(x) for x in (tmp_path / "out.jsonl").read_text(encoding="utf-8").splitlines()
    ]
    assert [r["id"] for r in rows] == ["rate", "prices"] and rows[0]["evidence"][0]["url"]
    assert rows[0]["queries"][0]["results"] == 2 and rows[0]["pages"][0]["status"] == "analyzed"


def test_a_second_run_continues_instead_of_starting_again(tmp_path: Path) -> None:
    path = gold(tmp_path, ONE, TWO)
    run(tmp_path, ["--gold", path, "--limit", "1"], **ports())
    later = ports()
    code, text = run(tmp_path, ["--gold", path], **later)
    assert code == 0 and "[1/1] prices" in text and "2 of 2 claims scored" in text
    again = ports()
    run(tmp_path, ["--gold", path], **again)
    assert again["search"].calls == 0
    fresh = ports()
    run(tmp_path, ["--gold", path, "--fresh"], **fresh)
    assert fresh["search"].calls > later["search"].calls


def test_a_broken_search_records_nothing(tmp_path: Path) -> None:
    search = Search(error=SearchFailed("search_auth", "key refused"))
    code, text = run(tmp_path, ["--gold", gold(tmp_path, ONE, TWO)], search=search, fetch=Fetch())
    assert code == 1 and search.calls == 1 and "0 of 2 claims scored" in text


def test_report_only_spends_nothing_and_notices_a_changed_claim(tmp_path: Path) -> None:
    run(tmp_path, ["--gold", gold(tmp_path, ONE)], **ports())
    changed = gold(tmp_path, {**ONE, "claim": SECOND})
    code, text = run(tmp_path, ["--gold", changed, "--report-only"])
    assert code == 0 and "0 of 1 claims scored" in text and "use --fresh): rate" in text


@pytest.mark.parametrize(
    "bad",
    [
        {**ONE, "expected": "maybe"},
        {"id": "x"},
        {**ONE, "claim_date": "Sunday"},
        {**ONE, "topic": "sport"},
    ],
)
def test_a_bad_gold_line_is_an_input_problem(tmp_path: Path, bad: dict[str, Any]) -> None:
    code, text = run(tmp_path, ["--gold", gold(tmp_path, bad)])
    assert code == 2 and "line 1" in text


@pytest.mark.parametrize(("name", "count"), [("verdicts_v1.jsonl", 10), ("verdicts_v2.jsonl", 20)])
def test_the_shipped_gold_files_are_valid_and_mix_kinds(name: str, count: int) -> None:
    items = load_gold(SHIPPED.with_name(name))
    assert len(items) == count
    assert {g.expected for g in items} == {"true", "false", "outdated", "unknown"}


class Dates(Search):
    seen: list[date | None]

    async def search(
        self, query: str, *, max_results: int, date_to: date | None
    ) -> list[SearchItem]:
        self.seen.append(date_to)
        return await super().search(query, max_results=max_results, date_to=date_to)


def test_the_date_limit_of_a_gold_claim_reaches_the_search(tmp_path: Path) -> None:
    search = Dates(("alpha.example", "beta.example"))
    search.seen = []
    row = {**ONE, "date_to": "2026-12-09"}
    code, text = run(tmp_path, ["--gold", gold(tmp_path, row)], search=search, fetch=Fetch())
    assert code == 0, text
    assert set(search.seen) == {date(2026, 12, 9)}


def test_a_rerun_with_a_cache_does_not_touch_the_web(tmp_path: Path) -> None:
    path, cache = gold(tmp_path, ONE), str(tmp_path / "web")
    first = ports()
    run(tmp_path, ["--gold", path, "--cache", cache], **first)
    again = ports()
    code, text = run(tmp_path, ["--gold", path, "--cache", cache, "--fresh"], **again)
    assert code == 0, text
    assert again["search"].calls == 0 and again["fetch"].urls == []
    assert "searches 1 reused, 0 new; pages 2 reused" in text and "-> supported (correct)" in text


def test_the_cause_of_a_stop_is_printed(tmp_path: Path) -> None:
    search = Search(error=SearchFailed("search_auth", "key refused"))
    _, text = run(tmp_path, ["--gold", gold(tmp_path, ONE)], search=search, fetch=Fetch())
    assert "cause:" in text and "key refused" in text
