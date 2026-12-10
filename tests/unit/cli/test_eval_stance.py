# ruff: noqa: E501
"""eval_stance: gold loading, the pure summary, and a run against a simulated Ollama server."""

import io
import json
from pathlib import Path
from typing import Any

import httpx
import pytest

from meridian.cli.eval_stance import GoldCase, RunResult, load_gold, main, summarize
from meridian.core.errors import ConfigError
from meridian.schemas import Stance

CONFIG = """
providers:
  local: {kind: ollama, base_url: "http://localhost:11434"}
roles:
  evidence_stance: [{provider: local, model: "test-model", family: fam}]
router: {retry_base_delay_s: 0, retry_jitter_s: 0, retry_max_attempts: 2, max_repairs: 1}
"""
P = "The Northern Reserve Bank raised its benchmark rate by 25 basis points on Tuesday, according to a statement."


def case(i: str, expected: str, split: str = "dev") -> dict[str, Any]:
    return {
        "id": i,
        "claim": "The bank raised its benchmark rate by 25 basis points.",
        "passage": P,
        "expected": expected,
        "split": split,
    }


def write_gold(tmp_path: Path, rows: list[dict[str, Any]]) -> str:
    path = tmp_path / "gold.jsonl"
    path.write_text("\n".join(json.dumps(r) for r in rows) + "\n", encoding="utf-8")
    return str(path)


def stance_reply(stance: str) -> str:
    return json.dumps(
        {
            "stance": stance,
            "quote": P[:60] if stance != "irrelevant" else "",
            "directness": "direct_secondary",
        }
    )


def serve(stances: list[str]) -> Any:
    queue = list(stances)

    def handler(request: httpx.Request) -> httpx.Response:
        body = {
            "model": "test-model",
            "message": {"role": "assistant", "content": stance_reply(queue.pop(0))},
            "prompt_eval_count": 5,
            "eval_count": 5,
        }
        return httpx.Response(200, json=body)

    return handler


def run(argv: list[str], handler: Any) -> tuple[int, str]:
    out = io.StringIO()
    return main(argv, transport=httpx.MockTransport(handler), out=out), out.getvalue()


def test_the_shipped_seed_gold_set_loads_and_records_who_reviewed_which_label() -> None:
    cases = load_gold(Path("evaluation/stance_gold/seed_hindu_2026-12-07.jsonl"))
    assert len(cases) == 12 and len({c.id for c in cases}) == 12
    assert {c.expected for c in cases} == {
        Stance.SUPPORTS,
        Stance.REFUTES,
        Stance.CONTEXT,
        Stance.IRRELEVANT,
    }
    assert all(c.split == "dev" for c in cases)
    confirmed = {c.id for c in cases if "owner confirmed" in c.labelled_by}
    assert confirmed == {"hindu-08", "hindu-09", "hindu-11"}
    assert all("owner to review" in c.labelled_by for c in cases if c.id not in confirmed)


def test_summarize_counts_each_kind_of_error() -> None:
    cases = [
        GoldCase(id="a", claim="c" * 10, passage="p", expected=Stance.SUPPORTS),
        GoldCase(id="b", claim="c" * 10, passage="p", expected=Stance.REFUTES),
        GoldCase(id="c", claim="c" * 10, passage="p", expected=Stance.CONTEXT),
    ]
    results = [
        RunResult("a", 1, 1, "supports", "supports"), RunResult("a", 1, 2, "context", "context"),
        RunResult("b", 1, 1, "supports", "context"), RunResult("b", 1, 2, "refutes", "refutes"),
        RunResult("c", 1, 1, "refutes", "refutes"), RunResult("c", 1, 2, "context", "context"),
        RunResult("a", 2, 1, "supports", "supports"),
    ]  # fmt: skip
    s = summarize(cases, results, 1)
    assert s == {
        "runs": 6, "errors": 0, "right": 3, "false_support": 1, "false_refute": 1, "missed_support": 1,
        "missed_refute": 1, "unstable_cases": 3, "cases": 3, "final_false_support": 0,
    }  # fmt: skip
    assert summarize(cases, results, 2)["runs"] == 1 and summarize(cases, results, 3)["runs"] == 0


def test_a_run_prints_every_attempt_and_a_summary_per_version(tmp_path: Path) -> None:
    config = tmp_path / "models.yaml"
    config.write_text(CONFIG, encoding="utf-8")
    gold = write_gold(tmp_path, [case("c1", "supports"), case("c2", "context")])
    # version 1: c1 right, c2 wrong (supports); version 2: both right. 2 cases x 1 repeat x 2 versions
    code, text = run(
        [gold, "--versions", "1", "2", "--repeats", "1", "--config", str(config)],
        serve(["supports", "supports", "supports", "context"]),
    )
    assert code == 0, text
    assert "4 model calls" in text and "evidence_stance@1: 1/2 answered runs match" in text
    assert "evidence_stance@2: 2/2 answered runs match" in text and "false supports: 1" in text
    assert "-- c2" in text and "ok c1" in text and "indicative only" in text


def test_a_support_the_guards_lower_is_counted_separately(tmp_path: Path) -> None:
    config = tmp_path / "models.yaml"
    config.write_text(CONFIG, encoding="utf-8")
    hedged = {
        "id": "h",
        "claim": "The bank raised its benchmark rate by 25 basis points.",
        "passage": "Analysts said the bank could raise its benchmark rate by 25 basis points next month.",
        "expected": "context",
        "split": "dev",
    }
    gold = write_gold(tmp_path, [hedged])

    def handler(request: httpx.Request) -> httpx.Response:
        reply = json.dumps(
            {
                "stance": "supports",
                "quote": "the bank could raise its benchmark rate by 25 basis points",
                "directness": "indirect",
            }
        )
        return httpx.Response(
            200, json={"model": "m", "message": {"role": "assistant", "content": reply}}
        )

    code, text = run([gold, "--versions", "2", "--repeats", "1", "--config", str(config)], handler)
    assert (
        code == 0
        and "false supports: 1" in text
        and "false supports AFTER the code guards: 0" in text
    )


def test_the_test_split_is_locked(tmp_path: Path) -> None:
    gold = write_gold(tmp_path, [case("t1", "supports", "test")])
    code, text = run([gold, "--split", "test"], serve([]))
    assert code == 2 and "locked" in text
    config = tmp_path / "models.yaml"
    config.write_text(CONFIG, encoding="utf-8")
    code, _ = run(
        [
            gold,
            "--split",
            "test",
            "--allow-test",
            "--repeats",
            "1",
            "--versions",
            "2",
            "--config",
            str(config),
        ],
        serve(["supports"]),
    )
    assert code == 0


@pytest.mark.parametrize("bad", ["not json\n", json.dumps({"id": "x"}) + "\n"])
def test_bad_gold_files_are_input_problems(tmp_path: Path, bad: str) -> None:
    path = tmp_path / "bad.jsonl"
    path.write_text(bad, encoding="utf-8")
    with pytest.raises(ConfigError):
        load_gold(path)
    code, text = run([str(path)], serve([]))
    assert code == 2 and "Problem" in text


def test_duplicate_ids_and_a_missing_role_are_input_problems(tmp_path: Path) -> None:
    dup = write_gold(tmp_path, [case("d", "supports"), case("d", "context")])
    code, text = run([dup], serve([]))
    assert code == 2 and "duplicate" in text
    config = tmp_path / "models.yaml"
    config.write_text(CONFIG.replace("evidence_stance:", "other_role:"), encoding="utf-8")
    ok = write_gold(tmp_path, [case("a", "supports")])
    code, text = run([ok, "--config", str(config)], serve([]))
    assert code == 2 and "evidence_stance" in text


def test_each_version_really_uses_its_own_prompt(tmp_path: Path) -> None:
    config = tmp_path / "models.yaml"
    config.write_text(CONFIG, encoding="utf-8")
    gold = write_gold(tmp_path, [case("c1", "supports")])
    systems: list[str] = []

    def handler(request: httpx.Request) -> httpx.Response:
        body = json.loads(request.content)
        systems.append(body["messages"][0]["content"])
        return httpx.Response(
            200,
            json={
                "model": "m",
                "message": {"role": "assistant", "content": stance_reply("supports")},
            },
        )

    code, _ = run(
        [gold, "--versions", "1", "2", "--repeats", "1", "--config", str(config)], handler
    )
    assert code == 0 and len(systems) == 2
    assert "NOT mentioning" not in systems[0] and "NOT mentioning" in systems[1]


def test_runs_without_an_answer_are_reported_and_not_counted_as_wrong() -> None:
    cases = [GoldCase(id="a", claim="c" * 10, passage="p", expected=Stance.SUPPORTS)]
    results = [
        RunResult("a", 1, 1, "supports", "supports"),
        RunResult("a", 1, 2, "error", "error", "budget_exhausted: x"),
    ]
    s = summarize(cases, results, 1)
    assert s["runs"] == 1 and s["errors"] == 1 and s["right"] == 1 and s["unstable_cases"] == 0


def test_a_failing_model_is_reported_with_its_reason_instead_of_silent_errors(
    tmp_path: Path,
) -> None:
    config = tmp_path / "models.yaml"
    config.write_text(CONFIG, encoding="utf-8")
    gold = write_gold(tmp_path, [case("c1", "supports")])

    def refuse(request: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError("refused")

    code, text = run([gold, "--versions", "1", "--repeats", "1", "--config", str(config)], refuse)
    assert (
        code == 0
        and "got=error (" in text
        and "runs WITHOUT an answer" in text
        and "first reason" in text
    )


def test_many_calls_do_not_exhaust_a_budget(tmp_path: Path) -> None:
    """The first real run died at call 29 of 72 on the 'standard' investigation budget."""
    config = tmp_path / "models.yaml"
    config.write_text(CONFIG, encoding="utf-8")
    gold = write_gold(tmp_path, [case(f"c{i}", "supports") for i in range(10)])
    code, text = run(
        [gold, "--versions", "1", "2", "--repeats", "5", "--config", str(config)],
        lambda r: httpx.Response(
            200,
            json={
                "model": "m",
                "message": {"role": "assistant", "content": stance_reply("supports")},
                "prompt_eval_count": 3000,
                "eval_count": 900,
            },
        ),
    )
    assert code == 0 and "WITHOUT an answer" not in text and "100 model calls" in text


def test_verbose_shows_the_quote_checklist_and_notes_of_each_run(tmp_path: Path) -> None:
    config = tmp_path / "models.yaml"
    config.write_text(CONFIG, encoding="utf-8")
    gold = write_gold(tmp_path, [case("c1", "supports")])

    def handler(request: httpx.Request) -> httpx.Response:
        reply = json.dumps(
            {
                "stance": "supports",
                "quote": "words that are not in the passage at all",
                "directness": "indirect",
                "facts": [{"fact": "f", "status": "found"}],
            }
        )
        return httpx.Response(
            200, json={"model": "m", "message": {"role": "assistant", "content": reply}}
        )

    code, quiet = run([gold, "--versions", "3", "--repeats", "1", "--config", str(config)], handler)
    code2, loud = run(
        [gold, "--versions", "3", "--repeats", "1", "--verbose", "--config", str(config)], handler
    )
    assert code == code2 == 0 and "quote=" not in quiet
    assert (
        "got=rejected (quote_not_in_passage)" in loud
        and "quote='words that are not" in loud
        and "facts=['found']" in loud
    )
