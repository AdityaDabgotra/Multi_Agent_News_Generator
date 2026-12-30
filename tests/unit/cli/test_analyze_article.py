# ruff: noqa: E501
"""analyze_article with fake search/fetch ports and a simulated Ollama server. SYNTHETIC data."""

import io
import json
import re
from datetime import UTC, date, datetime
from pathlib import Path
from typing import Any

import httpx
import pytest

from meridian.agents.a04_research import FetchedDocument, FetchFailed, SearchFailed, SearchItem
from meridian.cli.analyze_article import main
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


def run(tmp_path: Path, argv: list[str], **kw: Any) -> tuple[int, str]:
    config = tmp_path / "models.yaml"
    config.write_text(CONFIG, encoding="utf-8")
    out = io.StringIO()
    code = main(
        [*argv, "--config", str(config)], transport=httpx.MockTransport(ollama), out=out, **kw
    )
    return code, out.getvalue()


def article(tmp_path: Path, text: str = ARTICLE) -> str:
    path = tmp_path / "story.txt"
    path.write_text(text, encoding="utf-8-sig")  # PowerShell writes a byte order mark
    return str(path)


def test_each_checkable_claim_gets_its_own_verdict(tmp_path: Path) -> None:
    search = Search(("alpha.example", "beta.example"))
    code, text = run(
        tmp_path,
        [
            "--article",
            article(tmp_path),
            "--min-origins",
            "2",
            "--article-date",
            "2026-12-09",
            "--challenge",
            "off",
        ],
        search=search,
        fetch=Fetch(),
    )
    assert code == 0, text
    assert "Claims to check (2):" in text and f"[not_verifiable] {OPINION}" in text
    assert "=== Claim 1 of 2" in text and "=== Claim 2 of 2" in text
    assert f"1. supported (rule R5; origins for/against 2/0): {FIRST}" in text
    # the pages say nothing about 4.1 percent, so the number guard refuses their "supports"
    assert f"2. insufficient_evidence (rule R8; origins for/against 0/0): {SECOND}" in text
    assert "Searches: 4; pages fetched: 4" in text and search.calls == 4
    assert "none for the article as a whole" in text


def test_list_only_spends_no_search(tmp_path: Path) -> None:
    search = Search()
    code, text = run(
        tmp_path, ["--article", article(tmp_path), "--list-only"], search=search, fetch=Fetch()
    )
    assert code == 0 and "Claims to check (2):" in text and "Summary" not in text
    assert search.calls == 0 and "article date is unknown" in text


def test_the_claim_limit_is_respected(tmp_path: Path) -> None:
    code, text = run(
        tmp_path,
        ["--article", article(tmp_path), "--list-only", "--max-claims", "1"],
    )
    assert code == 0 and "Claims to check (1):" in text and f"[over_limit] {SECOND}" in text


def test_the_article_site_is_not_searched_for_evidence(tmp_path: Path) -> None:
    fetch = Fetch()
    code, text = run(
        tmp_path,
        ["--url", "https://origin.example/story", "--max-claims", "1"],
        search=Search(("origin.example", "alpha.example")),
        fetch=fetch,
    )
    assert code == 0, text
    assert "own site (origin.example)" in text
    assert fetch.urls == ["https://origin.example/story", "https://alpha.example/a"]


def test_a_copy_of_the_article_on_another_site_is_not_counted(tmp_path: Path) -> None:
    code, text = run(
        tmp_path,
        ["--article", article(tmp_path), "--max-claims", "1", "--min-origins", "2", "--verbose"],
        search=Search(("mirror.example", "alpha.example")),
        fetch=Fetch(copies=("mirror.example",)),
    )
    assert code == 0, text
    assert "COPY OF YOUR ARTICLE (not counted)" in text
    assert "origins for/against 1/0" in text and "unverified (rule R1" in text
    assert "key support: mirror.example" not in text


def test_a_broken_search_stops_before_the_next_claim(tmp_path: Path) -> None:
    search = Search(error=SearchFailed("search_auth", "key refused"))
    code, text = run(tmp_path, ["--article", article(tmp_path)], search=search, fetch=Fetch())
    assert code == 0 and search.calls == 1
    assert "Stopping here: search_failed" in text and f"2. not researched: {SECOND}" in text


def test_an_article_page_that_cannot_be_read_is_reported(tmp_path: Path) -> None:
    code, text = run(
        tmp_path, ["--url", "https://origin.example/x"], search=Search(), fetch=Fetch(fail=True)
    )
    assert code == 1 and "Cannot read the article page: blocked" in text


@pytest.mark.parametrize(
    "extra",
    [
        ["--max-claims", "0"],
        ["--min-worthiness", "2"],
        ["--article-date", "yesterday", "--list-only"],
    ],
)
def test_bad_arguments_are_input_problems(tmp_path: Path, extra: list[str]) -> None:
    code, _ = run(
        tmp_path, ["--article", article(tmp_path), *extra], search=Search(), fetch=Fetch()
    )
    assert code == 2


@pytest.mark.parametrize("name", ["missing.txt", "empty.txt"])
def test_a_missing_or_empty_article_is_an_input_problem(tmp_path: Path, name: str) -> None:
    (tmp_path / "empty.txt").write_text("  \n", encoding="utf-8")
    code, _ = run(tmp_path, ["--article", str(tmp_path / name), "--list-only"])
    assert code == 2


def test_tavily_without_a_key_fails_before_any_model_work(tmp_path: Path) -> None:
    code, text = run(
        tmp_path,
        ["--article", article(tmp_path), "--provider", "tavily", "--tools-config", str(tmp_path / "no.yaml")],
        fetch=Fetch(),
        environ={},
    )  # fmt: skip
    assert code == 2 and "TAVILY_API_KEY" in text and "Claims to check" not in text


def test_a_copy_does_not_satisfy_the_stop_rule(tmp_path: Path) -> None:
    code, text = run(
        tmp_path,
        ["--article", article(tmp_path), "--max-claims", "1", "--min-origins", "2"],
        search=Search(("mirror.example", "alpha.example", "beta.example")),
        fetch=Fetch(copies=("mirror.example",)),
    )
    assert code == 0, text
    assert "origins for/against 2/0" in text and "pages fetched: 3" in text


def test_a_readable_report_is_written_when_asked_for(tmp_path: Path) -> None:
    target = tmp_path / "out" / "report.html"
    code, text = run(
        tmp_path,
        ["--article", article(tmp_path), "--min-origins", "2", "--challenge", "off",
         "--max-claims", "1", "--report", str(target)],
        search=Search(("alpha.example", "beta.example")),
        fetch=Fetch(),
    )  # fmt: skip
    assert code == 0 and "Report written to" in text
    page = target.read_text(encoding="utf-8")
    assert FIRST in page and "Supported" in page and 'href="https://alpha.example/a"' in page
    assert SECOND in page and "over the claim limit" in page


def test_the_report_shows_what_was_found_but_not_counted(tmp_path: Path) -> None:
    target = tmp_path / "report.html"
    code, text = run(
        tmp_path,
        ["--article", article(tmp_path, SECOND), "--max-claims", "2", "--challenge", "off",
         "--report", str(target)],
        search=Search(("alpha.example", "beta.example")),
        fetch=Fetch(),
    )  # fmt: skip
    assert code == 0, text
    page = target.read_text(encoding="utf-8")
    # the pages are about a bank rate, so their "supports" of the inflation claim is not counted
    assert "Additional passages excluded from the verdict" in page
    assert PAGE_KEY[:90] in page
    assert (
        "names of the claim are not in the quote: october" in page and "Pages: 2 analyzed" in page
    )


def test_a_copy_of_the_article_is_labelled_as_such_in_the_report(tmp_path: Path) -> None:
    target = tmp_path / "report.html"
    code, text = run(
        tmp_path,
        ["--article", article(tmp_path), "--max-claims", "1", "--challenge", "off",
         "--report", str(target)],
        search=Search(("mirror.example",)),
        fetch=Fetch(copies=("mirror.example",)),
    )  # fmt: skip
    assert code == 0, text
    assert "same text as your article" in target.read_text(encoding="utf-8")


def test_an_article_check_can_be_repeated_from_saved_web_data(tmp_path: Path) -> None:
    argv = ["--article", article(tmp_path), "--max-claims", "1", "--challenge", "off",
            "--cache", str(tmp_path / "web")]  # fmt: skip
    hosts = ("alpha.example", "beta.example")
    run(tmp_path, argv, search=Search(hosts), fetch=Fetch())
    search, fetch = Search(hosts), Fetch()
    code, text = run(tmp_path, argv, search=search, fetch=fetch)
    assert code == 0, text
    assert search.calls == 0 and fetch.urls == [] and "searches 3 reused, 0 new" in text


def test_analyze_article_with_plan_template_and_profile(tmp_path: Path) -> None:
    argv = [
        "--article", article(tmp_path), "--max-claims", "1", "--challenge", "off",
        "--plan", "template", "--profile", "standard",
    ]  # fmt: skip
    code, text = run(
        tmp_path, argv, search=Search(("alpha.example", "beta.example")), fetch=Fetch()
    )
    assert code == 0, text
    assert "Summary (one verdict per claim" in text


def test_analyze_article_persists_to_sqlite_and_writes_editorial_article(tmp_path: Path) -> None:
    db_path = tmp_path / "meridian.db"
    article_json = tmp_path / "editorial.json"
    argv = [
        "--article", article(tmp_path), "--max-claims", "1", "--challenge", "off",
        "--db", str(db_path), "--write-article", "news", "--article-out", str(article_json),
    ]  # fmt: skip
    code, text = run(
        tmp_path, argv, search=Search(("alpha.example", "beta.example")), fetch=Fetch()
    )
    assert code == 0, text
    assert "Editorial gate:" in text and article_json.exists()
    from meridian.db import SqliteCaseStore

    store = SqliteCaseStore(db_path)
    try:
        invs = store.list_investigations()
        assert len(invs) == 1 and invs[0].stage == "completed"
        assert len(store.list_audit()) == 1
    finally:
        store.close()
