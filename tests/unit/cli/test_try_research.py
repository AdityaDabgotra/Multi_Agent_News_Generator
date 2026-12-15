# ruff: noqa: E501
"""try_research with injected fake search/fetch ports and a simulated Ollama server. SYNTHETIC data."""

import io
import json
import re
from datetime import UTC, date, datetime
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import httpx
import pytest

from meridian.agents.a04_research import FetchedDocument, FetchFailed, SearchFailed, SearchItem
from meridian.cli import try_research
from meridian.cli.try_research import (
    GatewayFetchPort,
    SearchProviderPort,
    _print_key,
    _support_dates,
    adversarial_outcome,
    main,
    research_line,
)
from meridian.evidence import SnapshotError, build_snapshot
from meridian.schemas import AdversarialOutcome, Stance
from meridian.tools.search import SearchError

NOW = datetime(2026, 12, 10, tzinfo=UTC)
CONFIG = """
providers:
  local: {kind: ollama, base_url: "http://localhost:11434"}
roles:
  reader_extract:   [{provider: local, model: "test-model", family: fam}]
  evidence_stance:  [{provider: local, model: "test-model", family: fam}]
  evidence_context: [{provider: local, model: "test-model", family: fam}]
router: {retry_base_delay_s: 0, retry_jitter_s: 0, retry_max_attempts: 2, max_repairs: 1}
"""
KEY = "The Northern Reserve Bank raised its benchmark rate by 25 basis points on Tuesday, according to a statement from its committee."
FILLER = "\n\n".join(
    "The bank holds regular meetings of its monetary committee in the capital city of the country."
    for _ in range(6)
)
CLAIM = "The Northern Reserve Bank raised its benchmark rate by 25 basis points on Tuesday."


def ollama(request: httpx.Request) -> httpx.Response:
    body = json.loads(request.content)
    system, user = body["messages"][0]["content"], body["messages"][1]["content"]
    match = re.search(r"<untrusted_document[^>]*>\n(.*?)\n</untrusted_document>", user, re.S)
    doc = match.group(1) if match else ""
    if "extract up to" in system:
        text = json.dumps({"passages": [doc.split("\n\n")[0]]})
    elif "You assess whether one passage" in system:
        text = json.dumps(
            {
                "stance": "supports",
                "quote": doc.split("\n\n")[0][:90],
                "directness": "direct_secondary",
            }
        )
    else:
        text = json.dumps(
            {
                "addresses_claim": True,
                "changes_meaning": False,
                "reason": "",
                "revised_stance": "supports",
            }
        )
    return httpx.Response(
        200,
        json={
            "model": "test-model",
            "message": {"role": "assistant", "content": text},
            "prompt_eval_count": 10,
            "eval_count": 5,
        },
    )


class Search:
    def __init__(self, outcome: Any) -> None:
        self.outcome = outcome

    async def search(
        self, query: str, *, max_results: int, date_to: date | None
    ) -> list[SearchItem]:
        if isinstance(self.outcome, BaseException):
            raise self.outcome
        return self.outcome  # type: ignore[no-any-return]


class Fetch:
    async def fetch(self, url: str) -> FetchedDocument:
        snapshot, text = build_snapshot(
            url=url,
            final_url=url,
            retrieved_at=NOW,
            text=f"{KEY}\n\n" + " ".join(f"{url[8:12]}w{k}" for k in range(120)),
            extraction_method="trafilatura",
            extraction_quality=1.0,
            tool="test",
        )
        return FetchedDocument(snapshot=snapshot, text=text)


def setup(tmp_path: Path) -> str:
    path = tmp_path / "models.yaml"
    path.write_text(CONFIG, encoding="utf-8")
    return str(path)


def run(argv: list[str], **kw: Any) -> tuple[int, str]:
    out = io.StringIO()
    code = main(argv, transport=httpx.MockTransport(ollama), out=out, **kw)
    return code, out.getvalue()


def items(*hosts: str) -> list[SearchItem]:
    return [SearchItem(url=f"https://{h}/a", title="t", snippet="s") for h in hosts]


def test_a_run_prints_rounds_pages_sites_and_cost(tmp_path: Path) -> None:
    code, text = run(
        ["--claim", CLAIM, "--config", setup(tmp_path), "--min-sites", "2", "--challenge", "off"],
        search=Search(items("alpha.example", "beta.example", "gamma.example")),
        fetch=Fetch(),
    )
    assert code == 0, text
    assert (
        "Round 1:" in text
        and "[analyzed] alpha.example" in text
        and "alpha.example: supports=1" in text
    )
    assert "Stopped: enough_origins" in text and "Origins supporting: 2" in text
    assert (
        "Independent origins" in text
        and "origin 1: alpha.example" in text
        and "origin 2: beta.example" in text
    )
    assert "Searches (= Tavily credits when using Tavily): 1; pages fetched: 2" in text
    assert "not a verdict" in text and "Model calls:" in text
    assert "Automatic verdict" in text and "supported  (rule R5" in text and "UNCALIBRATED" in text
    assert (
        "key support: alpha.example" in text
        and "missing: no primary or official source was found" in text
    )


def test_a_search_that_cannot_work_is_reported_not_crashed(tmp_path: Path) -> None:
    code, text = run(
        ["--claim", CLAIM, "--config", setup(tmp_path)],
        search=Search(SearchFailed("search_auth", "key refused")),
        fetch=Fetch(),
    )
    assert (
        code == 0
        and "Stopped: search_failed" in text
        and "search_auth" in text
        and "(no evidence found)" in text
    )


def test_tavily_needs_its_key_in_the_environment(tmp_path: Path) -> None:
    code, text = run(
        [
            "--claim",
            CLAIM,
            "--config",
            setup(tmp_path),
            "--provider",
            "tavily",
            "--tools-config",
            str(tmp_path / "none.yaml"),
        ],
        fetch=Fetch(),
        environ={},
    )
    assert code == 2 and "search_auth" in text and "TAVILY_API_KEY" in text


@pytest.mark.parametrize(
    ("claim", "extra"),
    [
        ("short", []),
        (CLAIM, ["--max-rounds", "9"]),
        (CLAIM, ["--max-pages", "0"]),
        (CLAIM, ["--min-sites", "11"]),
        (CLAIM, ["--date-to", "tomorrow"]),
    ],
)
def test_bad_inputs_are_input_problems(tmp_path: Path, claim: str, extra: list[str]) -> None:
    code, _ = run(
        ["--claim", claim, "--config", setup(tmp_path), *extra], search=Search([]), fetch=Fetch()
    )
    assert code == 2


def test_missing_model_roles_are_a_configuration_problem(tmp_path: Path) -> None:
    path = tmp_path / "models.yaml"
    path.write_text(
        CONFIG.replace(
            '  evidence_context: [{provider: local, model: "test-model", family: fam}]\n', ""
        ),
        encoding="utf-8",
    )
    code, text = run(["--claim", CLAIM, "--config", str(path)], search=Search([]), fetch=Fetch())
    assert code == 2 and "evidence_context" in text


def test_the_date_cutoff_reaches_the_search_port(tmp_path: Path) -> None:
    seen: list[Any] = []

    class Spy(Search):
        async def search(
            self, query: str, *, max_results: int, date_to: date | None
        ) -> list[SearchItem]:
            seen.append(date_to)
            return []

    code, _ = run(
        [
            "--claim",
            CLAIM,
            "--config",
            setup(tmp_path),
            "--date-to",
            "2026-12-01",
            "--max-rounds",
            "1",
        ],
        search=Spy([]),
        fetch=Fetch(),
    )
    assert code == 0 and seen == [date(2026, 12, 1)]


def test_the_search_adapter_maps_hits_and_errors() -> None:
    import asyncio

    class Hit:
        url, title, snippet = "https://a.example/x", "T", "S"
        published_at = NOW

    class Response:
        hits = [Hit()]

    class Provider:
        def __init__(self, fail: bool) -> None:
            self.fail = fail

        async def search(self, query: Any) -> Any:
            if self.fail:
                raise SearchError("search_rate_limited", "slow down", retryable=True)
            assert query.max_results == 7 and query.date_to == date(2026, 1, 2)
            return Response()

    ok = asyncio.run(
        SearchProviderPort(Provider(False)).search("q", max_results=7, date_to=date(2026, 1, 2))
    )
    assert ok == [SearchItem(url="https://a.example/x", title="T", snippet="S", published_at=NOW)]
    with pytest.raises(SearchFailed) as caught:
        asyncio.run(SearchProviderPort(Provider(True)).search("q", max_results=7, date_to=None))
    assert caught.value.code == "search_rate_limited" and caught.value.retryable is True


def test_the_fetch_adapter_turns_snapshot_problems_into_fetch_failures(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    import asyncio

    async def boom(*args: Any, **kwargs: Any) -> Any:
        raise SnapshotError("disk full")

    monkeypatch.setattr(try_research, "fetch_and_snapshot", boom)
    port = GatewayFetchPort(object(), object(), None)  # type: ignore[arg-type]
    with pytest.raises(FetchFailed) as caught:
        asyncio.run(port.fetch("https://a.example/x"))
    assert caught.value.code == "snapshot_error" and "disk full" in caught.value.detail


def test_the_fetch_attempt_limit_can_be_set_on_the_command_line(tmp_path: Path) -> None:
    class Failing(Fetch):
        count = 0

        async def fetch(self, url: str) -> FetchedDocument:
            Failing.count += 1
            raise FetchFailed("http_error", "HTTP 403")

    code, text = run(
        ["--claim", CLAIM, "--config", setup(tmp_path), "--max-fetches", "2", "--max-rounds", "1"],
        search=Search(items("a.example", "b.example", "c.example", "d.example")),
        fetch=Failing(),
    )
    assert code == 0 and Failing.count == 2 and "Stopped: max_fetches" in text


def test_the_verdict_can_be_switched_off_and_the_policy_file_is_read(tmp_path: Path) -> None:
    argv = ["--claim", CLAIM, "--config", setup(tmp_path), "--min-sites", "2"]
    code, text = run(
        [*argv, "--no-verdict"],
        search=Search(items("alpha.example", "beta.example")),
        fetch=Fetch(),
    )
    assert code == 0 and "Automatic verdict" not in text
    strict = tmp_path / "policy.yaml"
    strict.write_text("version: strict-test\nmin_coverage: 0.95\n", encoding="utf-8")
    code, text = run(
        [*argv, "--policy", str(strict)],
        search=Search(items("alpha.example", "beta.example")),
        fetch=Fetch(),
    )
    assert code == 0 and "policy strict-test" in text and "unverified  (rule R1" in text


def test_a_broken_policy_file_is_an_input_problem(tmp_path: Path) -> None:
    bad = tmp_path / "policy.yaml"
    bad.write_text("min_coverage: 7\n", encoding="utf-8")
    code, text = run(
        ["--claim", CLAIM, "--config", setup(tmp_path), "--policy", str(bad)],
        search=Search(items("alpha.example")),
        fetch=Fetch(),
    )
    assert code == 2 and "Problem" in text


def test_a_run_that_was_cut_short_cannot_produce_a_confident_verdict(tmp_path: Path) -> None:
    """Three origins were read, then the second search failed for good: the label must say so."""
    outcomes: list[Any] = [
        items("alpha.example", "beta.example", "gamma.example"),
        SearchFailed("search_quota_exhausted", "no credits"),
    ]

    class Sequence(Search):
        async def search(
            self, query: str, *, max_results: int, date_to: date | None
        ) -> list[SearchItem]:
            outcome = outcomes.pop(0)
            if isinstance(outcome, BaseException):
                raise outcome
            return outcome  # type: ignore[no-any-return]

    code, text = run(
        ["--claim", CLAIM, "--config", setup(tmp_path), "--min-origins", "5", "--max-rounds", "2"],
        search=Sequence([]),
        fetch=Fetch(),
    )
    assert code == 0 and "Stopped: search_failed" in text
    assert (
        "unverified  (rule R1" in text
        and "coverage 0.50" in text
        and "missing: the research stopped early" in text
    )


class Challenge(Search):
    """The refutation queries find ``counter``; every other query finds ``main``."""

    def __init__(self, main: list[SearchItem], counter: list[SearchItem]) -> None:
        super().__init__(main)
        self.counter = counter

    async def search(
        self, query: str, *, max_results: int, date_to: date | None
    ) -> list[SearchItem]:
        return (
            self.counter
            if query.endswith("false")
            else await super().search(query, max_results=max_results, date_to=date_to)
            if "correction" not in query
            else []
        )


@pytest.mark.parametrize(
    ("counter", "expected"),
    [(("gamma", "delta"), "none_found, 2 page(s)"), (("gamma",), "not_run, 1 page(s)")],
)
def test_one_page_is_not_enough_to_say_nothing_was_found(
    tmp_path: Path, counter: tuple[str, ...], expected: str
) -> None:
    code, text = run(
        ["--claim", CLAIM, "--config", setup(tmp_path), "--min-sites", "2"],
        search=Challenge(
            items("alpha.example", "beta.example"), items(*(f"{h}.example" for h in counter))
        ),
        fetch=Fetch(),
    )
    assert code == 0, text
    assert f"refutation search: {expected}" in text
    assert ("no adversarial (refutation-seeking) check" in text) == expected.startswith("not_run")


class Denying(Fetch):
    async def fetch(self, url: str) -> FetchedDocument:
        document = await super().fetch(url)
        if "denial" not in url:
            return document
        snapshot, text = build_snapshot(
            url=url,
            final_url=url,
            retrieved_at=NOW,
            text=document.text.replace(
                KEY,
                "The Northern Reserve Bank denied that it raised its benchmark rate by 25 basis points on Tuesday, a spokesperson said.",
            ),
            extraction_method="trafilatura",
            extraction_quality=1.0,
            tool="test",
        )
        return FetchedDocument(snapshot=snapshot, text=text)


def denying_ollama(request: httpx.Request) -> httpx.Response:
    body = json.loads(request.content)
    system, user = body["messages"][0]["content"], body["messages"][1]["content"]
    response = ollama(request)
    if "You assess whether one passage" in system and "denied" in user:
        reply = response.json()
        content = json.loads(reply["message"]["content"])
        content["stance"] = "refutes"
        content["quote"] = "The Northern Reserve Bank denied that it raised its benchmark rate"
        reply["message"]["content"] = json.dumps(content)
        return httpx.Response(200, json=reply)
    return response


def test_counter_evidence_found_by_the_refutation_search_changes_the_label(tmp_path: Path) -> None:
    out = io.StringIO()
    code = main(
        ["--claim", CLAIM, "--config", setup(tmp_path), "--min-sites", "2"],
        transport=httpx.MockTransport(denying_ollama),
        out=out,
        search=Challenge(items("alpha.example", "beta.example"), items("denial.example")),
        fetch=Denying(),
    )
    text = out.getvalue()
    assert code == 0, text
    assert "(refutation)" in text and "refutation search: found_refutation" in text
    assert "mixed_evidence  (rule R6" in text


def test_only_what_the_refutation_search_found_counts_as_its_finding() -> None:
    first_round = SimpleNamespace(evidence_id=1, stance=Stance.REFUTES, origin_group_id=1)
    output = SimpleNamespace(
        origins=[],
        evidence=[first_round],
        challenge_evidence_ids=[],
        challenge_pages_read=2,
        challenge_stop="queries_exhausted",
    )
    assert adversarial_outcome(output) is AdversarialOutcome.NONE_FOUND


class Dated(Fetch):
    """Every page was published long before the claim."""

    async def fetch(self, url: str) -> FetchedDocument:
        document = await super().fetch(url)
        snapshot, text = build_snapshot(
            url=url,
            final_url=url,
            retrieved_at=NOW,
            text=document.text,
            extraction_method="trafilatura",
            extraction_quality=1.0,
            tool="test",
            published_at=datetime(2025, 3, 4, tzinfo=UTC),
        )
        return FetchedDocument(snapshot=snapshot, text=text)


@pytest.mark.parametrize(
    ("claim_date", "label"),
    [
        ("2026-12-09", "outdated_or_misleading_context  (rule R2"),
        ("2025-03-04", "supported  (rule R5"),
    ],
)
def test_old_reports_do_not_support_a_claim_about_this_week(
    tmp_path: Path, claim_date: str, label: str
) -> None:
    code, text = run(
        ["--claim", CLAIM, "--config", setup(tmp_path), "--min-sites", "2",
         "--challenge", "off", "--claim-date", claim_date],
        search=Search(items("alpha.example", "beta.example")),
        fetch=Dated(),
    )  # fmt: skip
    assert code == 0, text
    assert label in text and "time: 'Tuesday' read on" in text
    assert ("-> old_as_new" in text) == (claim_date == "2026-12-09")


def test_a_bad_claim_date_is_an_input_problem(tmp_path: Path) -> None:
    code, text = run(
        ["--claim", CLAIM, "--config", setup(tmp_path), "--claim-date", "Sunday"],
        search=Search([]),
        fetch=Fetch(),
    )
    assert code == 2 and "--claim-date" in text


def test_only_counted_supporting_pages_are_dated() -> None:
    def item(stance: Stance, day: int, group: int) -> SimpleNamespace:
        return SimpleNamespace(
            stance=stance, published_at=datetime(2026, 12, day, tzinfo=UTC), origin_group_id=group
        )

    output = SimpleNamespace(
        origins=[SimpleNamespace(group_id=9, copy_of_input=True)],
        evidence=[
            item(Stance.SUPPORTS, 1, 1),
            item(Stance.CONTEXT, 8, 2),
            item(Stance.SUPPORTS, 8, 9),
        ],
    )
    assert _support_dates(output) == [date(2026, 12, 1)]


def test_a_key_quote_says_why_when_the_code_stepped_in() -> None:
    item = SimpleNamespace(publisher="a.example", excerpt="Text.", url="https://a.example/x")
    out = io.StringIO()
    _print_key(out, "support", item, ["model: supports"])
    assert "why:" not in out.getvalue()
    _print_key(out, "refutation", item, ["model: supports", "derived from the checklist"])
    assert "why: model: supports; derived from the checklist" in out.getvalue()


def test_a_model_error_is_named_under_the_pages_line() -> None:
    failed = SimpleNamespace(status="model_failed", detail="the model API returned HTTP 503")
    output = SimpleNamespace(
        documents=[failed], queries=[], stop_reason="model_unavailable", origins=[], evidence=[],
        challenge_evidence_ids=[], challenge_pages_read=0, challenge_stop=None,
    )  # fmt: skip
    assert "Model error: the model API returned HTTP 503" in research_line(output)


def test_try_research_accepts_plan_and_profile_flags(tmp_path: Path) -> None:
    cfg = tmp_path / "models.yaml"
    cfg.write_text(CONFIG, encoding="utf-8")
    out = io.StringIO()
    code = main(
        [
            "--claim", CLAIM, "--config", str(cfg), "--provider", "fixture",
            "--plan", "template", "--profile", "standard",
            "--max-rounds", "1", "--max-pages", "2", "--min-origins", "2", "--challenge", "off",
        ],
        transport=httpx.MockTransport(ollama),
        search=Search(
            [
                SearchItem(url="https://alpha.example/p", title="Alpha", snippet="Bank raised rates."),
                SearchItem(url="https://beta.example/p", title="Beta", snippet="Bank raised rates."),
            ]
        ),
        fetch=Fetch(),
        out=out,
    )  # fmt: skip
    assert code == 0, out.getvalue()
    assert "Automatic verdict" in out.getvalue()
