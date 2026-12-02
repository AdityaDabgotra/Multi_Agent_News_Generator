import io
import json
from pathlib import Path
from typing import Any

import httpx

from meridian.cli.try_extractor import SAMPLE_ARTICLE, main

CONFIG = """
providers:
  local: {kind: ollama, base_url: "http://localhost:11434"}
roles:
  claim_extract:
    - {provider: local, model: "test-model", family: fam}
router: {retry_base_delay_s: 0, retry_jitter_s: 0, retry_max_attempts: 2, max_repairs: 1}
"""

Q1 = "raised its benchmark interest rate by 25 basis points on Tuesday"
Q2 = "Inflation reached 4.1 percent in October"


def config_file(tmp_path: Path) -> str:
    path = tmp_path / "models.yaml"
    path.write_text(CONFIG, encoding="utf-8")
    return str(path)


def reply(text: str) -> dict[str, Any]:
    return {
        "model": "test-model",
        "message": {"role": "assistant", "content": text},
        "prompt_eval_count": 100,
        "eval_count": 50,
    }


def claims_json() -> str:
    return json.dumps(
        {
            "claims": [
                {
                    "text": (
                        "The Northern Reserve Bank raised its benchmark interest rate "
                        "by 25 basis points."
                    ),
                    "original_quote": Q1,
                    "claim_type": "event",
                    "check_worthiness": 0.9,
                    "verifiable": True,
                },
                {
                    "text": "Inflation reached 4.1 percent in October, per the finance ministry.",
                    "original_quote": Q2,
                    "claim_type": "statistic",
                    "check_worthiness": 0.8,
                    "verifiable": True,
                },
                {
                    "text": "The central bank governor resigned on Wednesday.",
                    "original_quote": "The governor resigned on Wednesday",
                    "claim_type": "event",
                    "check_worthiness": 0.5,
                    "verifiable": True,
                },
            ]
        }
    )


def run(argv: list[str], handler: Any) -> tuple[int, str]:
    out = io.StringIO()
    code = main(argv, transport=httpx.MockTransport(handler), out=out)
    return code, out.getvalue()


def test_ping_success_reports_model_and_speed(tmp_path: Path) -> None:
    code, text = run(
        ["ping", "--config", config_file(tmp_path)],
        lambda r: httpx.Response(200, json=reply('{"ok": true}')),
    )
    assert code == 0
    assert "OK" in text and "test-model" in text and "tokens/s" in text


def test_ping_when_server_is_down_prints_a_hint_and_fails(tmp_path: Path) -> None:
    def refuse(request: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError("refused")

    code, text = run(["ping", "--config", config_file(tmp_path)], refuse)
    assert code == 1
    assert "provider_down" in text and "ollama serve" in text and "Hint" in text


def test_extract_prints_claims_drops_invented_ones_and_reports_usage(tmp_path: Path) -> None:
    code, text = run(
        ["extract", "--config", config_file(tmp_path)],
        lambda r: httpx.Response(200, json=reply(claims_json())),
    )
    assert code == 0
    assert "Extracted 2 claims" in text
    assert "raised its benchmark interest rate" in text and Q2 in text
    assert "resigned" not in text.split("Warning:")[0]  # the invented claim is not listed
    assert "quote_not_in_article" in text and "Usage:" in text


def test_extract_json_flag_and_record_file(tmp_path: Path) -> None:
    record = tmp_path / "golden.jsonl"
    code, text = run(
        ["extract", "--config", config_file(tmp_path), "--json", "--record", str(record)],
        lambda r: httpx.Response(200, json=reply(claims_json())),
    )
    assert code == 0
    payload = json.loads(text[text.index("[\n") :])
    assert len(payload) == 2 and payload[0]["claim_type"] == "event"
    assert len(record.read_text(encoding="utf-8").splitlines()) == 1


def test_extract_reads_a_custom_article_file(tmp_path: Path) -> None:
    article = tmp_path / "a.txt"
    article.write_text(
        "Inflation reached 4.1 percent in October, the ministry said.", encoding="utf-8"
    )
    code, text = run(
        ["extract", "--config", config_file(tmp_path), "--article", str(article)],
        lambda r: httpx.Response(200, json=reply(claims_json())),
    )
    assert code == 0 and "Extracted 1 claims" in text


def test_extract_with_unusable_model_output_fails_with_schema_hint(tmp_path: Path) -> None:
    code, text = run(
        ["extract", "--config", config_file(tmp_path)],
        lambda r: httpx.Response(200, json=reply("I refuse to answer in JSON.")),
    )
    assert code == 1 and "schema_invalid" in text and "Hint" in text


def test_bad_config_path_and_unknown_role_and_missing_article_exit_with_code_2(
    tmp_path: Path,
) -> None:
    ok = lambda r: httpx.Response(200, json=reply("{}"))  # noqa: E731
    assert run(["ping", "--config", str(tmp_path / "missing.yaml")], ok)[0] == 2
    assert run(["ping", "--config", config_file(tmp_path), "--role", "nope"], ok)[0] == 2
    assert (
        run(
            ["extract", "--config", config_file(tmp_path), "--article", str(tmp_path / "x.txt")], ok
        )[0]
        == 2
    )


def test_builtin_sample_is_synthetic_and_contains_the_expected_quotes() -> None:
    assert (
        Q1 in SAMPLE_ARTICLE and Q2 in SAMPLE_ARTICLE and "Northern Reserve Bank" in SAMPLE_ARTICLE
    )


# ---- diagnostics for the real-world failure: a "thinking" model returns an empty answer -------


def ollama_diag_handler(
    *,
    thinking_breaks_unless_think_false: bool = True,
    tags: list[str] | None = None,
    all_fail: bool = False,
):  # type: ignore[no-untyped-def]
    names = ["test-model:latest"] if tags is None else tags

    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path == "/api/version":
            return httpx.Response(200, json={"version": "0.9.9"})
        if request.url.path == "/api/tags":
            return httpx.Response(200, json={"models": [{"name": n} for n in names]})
        body = json.loads(request.content)
        if all_fail:
            return httpx.Response(200, json=reply("I cannot comply"))
        if thinking_breaks_unless_think_false and body.get("think") is not False:
            message = {"role": "assistant", "content": "", "thinking": "hmm " * 50}
            return httpx.Response(200, json={"model": "test-model", "message": message})
        return httpx.Response(200, json=reply('{"ok": true}'))

    return handler


def test_ping_uses_a_token_budget_big_enough_for_thinking_models(tmp_path: Path) -> None:
    seen: dict[str, Any] = {}

    def handler(request: httpx.Request) -> httpx.Response:
        seen["num_predict"] = json.loads(request.content)["options"]["num_predict"]
        return httpx.Response(200, json=reply('{"ok": true}'))

    code, _ = run(["ping", "--config", config_file(tmp_path)], handler)
    assert code == 0 and seen["num_predict"] >= 512


def test_ping_failure_shows_the_models_last_output_and_the_thinking_hint(tmp_path: Path) -> None:
    code, text = run(
        ["ping", "--config", config_file(tmp_path)], lambda r: httpx.Response(200, json=reply(""))
    )
    assert code == 1
    assert "schema_invalid" in text and "Last model output" in text and "''" in text
    assert "think: false" in text


def test_ping_failure_with_garbage_shows_the_garbage(tmp_path: Path) -> None:
    code, text = run(
        ["ping", "--config", config_file(tmp_path)],
        lambda r: httpx.Response(200, json=reply("Sure! I would be happy to help.")),
    )
    assert code == 1 and "Sure! I would be happy to help." in text


def test_diagnose_finds_that_think_false_fixes_an_empty_answer(tmp_path: Path) -> None:
    code, text = run(["diagnose", "--config", config_file(tmp_path)], ollama_diag_handler())
    assert code == 0
    assert "server version: 0.9.9" in text and "test-model:latest" in text
    assert "think=None" in text and "not valid" in text and "thinking=200 chars" in text
    assert "think=False" in text and "VALID" in text
    assert "json_mode: schema" in text and "think: false" in text  # the recommendation


def test_diagnose_recommends_no_think_line_when_default_works(tmp_path: Path) -> None:
    handler = ollama_diag_handler(thinking_breaks_unless_think_false=False)
    code, text = run(["diagnose", "--config", config_file(tmp_path), "--quick"], handler)
    assert (
        code == 0 and "json_mode: schema" in text and "think:" not in text.split("Recommended")[1]
    )


def test_diagnose_reports_when_nothing_works(tmp_path: Path) -> None:
    code, text = run(
        ["diagnose", "--config", config_file(tmp_path)], ollama_diag_handler(all_fail=True)
    )
    assert code == 1 and "No setting produced valid JSON" in text


def test_diagnose_detects_a_model_that_is_not_downloaded(tmp_path: Path) -> None:
    code, text = run(
        ["diagnose", "--config", config_file(tmp_path)], ollama_diag_handler(tags=["other:1b"])
    )
    assert (
        code == 1
        and "not downloaded" in text
        and "ollama pull test-model" in text
        and "other:1b" in text
    )


def test_diagnose_when_server_is_down(tmp_path: Path) -> None:
    def refuse(request: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError("refused")

    code, text = run(["diagnose", "--config", config_file(tmp_path)], refuse)
    assert code == 1 and "ollama serve" in text


def test_diagnose_rejects_non_ollama_providers(tmp_path: Path) -> None:
    path = tmp_path / "hosted.yaml"
    path.write_text(
        "providers: {h: {kind: openai_compatible, base_url: 'https://x.test/v1'}}\n"
        "roles: {claim_extract: [{provider: h, model: m, family: f}]}\n",
        encoding="utf-8",
    )
    code, text = run(["diagnose", "--config", str(path)], lambda r: httpx.Response(200, json={}))
    assert code == 2 and "only supports Ollama" in text


def test_extract_verbose_lists_dropped_claims_and_reanchoring(tmp_path: Path) -> None:
    paraphrased = {
        "text": "The Northern Reserve Bank raised its benchmark interest rate by 25 basis points.",
        "original_quote": "Northern Reserve Bank raised the benchmark interest rate by 25 basis",
        "claim_type": "event",
        "check_worthiness": 0.9,
        "verifiable": True,
    }
    invented = {
        "text": "The governor resigned on Wednesday.",
        "original_quote": "The governor resigned on Wednesday",
        "claim_type": "event",
        "check_worthiness": 0.5,
        "verifiable": True,
    }
    body = reply(json.dumps({"claims": [paraphrased, invented]}))
    handler = lambda r: httpx.Response(200, json=body)  # noqa: E731
    quiet_code, quiet = run(["extract", "--config", config_file(tmp_path)], handler)
    code, text = run(["extract", "--config", config_file(tmp_path), "--verbose"], handler)
    assert code == quiet_code == 0
    assert "Dropped claims" not in quiet and "Dropped claims" in text
    assert "[quote_not_in_article]" in text and "The governor resigned on Wednesday." in text
    assert "anchored to the closest article sentence" in text
    assert "Northern Reserve Bank raised its benchmark" in text  # the rescued claim is listed


def test_diagnose_prefers_the_fast_setting_even_when_the_default_is_also_valid(
    tmp_path: Path,
) -> None:
    """Real-world case: default (thinking) was valid but ~20x slower than think=False."""
    import time

    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path == "/api/version":
            return httpx.Response(200, json={"version": "0.9.9"})
        if request.url.path == "/api/tags":
            return httpx.Response(200, json={"models": [{"name": "test-model:latest"}]})
        if json.loads(request.content).get("think") is not False:
            time.sleep(1.3)  # slow thinking variant, still valid JSON in the end
        return httpx.Response(200, json=reply('{"ok": true}'))

    code, text = run(["diagnose", "--config", config_file(tmp_path), "--quick"], handler)
    assert code == 0
    recommended = text.split("Recommended settings")[1]
    assert "think: false" in recommended and "json_mode: schema" in recommended
    assert "differ a lot in speed" in text


def test_extract_verbose_explains_reanchored_and_number_drops(tmp_path: Path) -> None:
    distorted = {
        "text": "The Northern Reserve Bank raised its interest rate by 2.5 percentage points.",
        "original_quote": "raised its benchmark interest rate by 25 basis points on Tuesday",
        "claim_type": "event",
        "check_worthiness": 0.9,
        "verifiable": True,
    }
    paraphrased = {
        "text": "Inflation reached 4.1 percent in October.",
        "original_quote": "Inflation hit 4.1 percent in October the finance ministry said",
        "claim_type": "statistic",
        "check_worthiness": 0.8,
        "verifiable": True,
    }
    body = reply(json.dumps({"claims": [distorted, paraphrased]}))
    handler = lambda r: httpx.Response(200, json=body)  # noqa: E731
    code, text = run(["extract", "--config", config_file(tmp_path), "--verbose"], handler)
    assert code == 0
    assert "[number_not_in_quote]" in text and "numbers not found in the quoted text: 2.5" in text
    assert "Re-anchored claims" in text
    assert "model's quote: 'Inflation hit 4.1 percent in October the finance ministry said'" in text
    assert (
        "anchored to:   'Inflation reached 4.1 percent in October, the finance ministry said"
        in text
    )
    quiet_code, quiet = run(["extract", "--config", config_file(tmp_path)], handler)
    assert quiet_code == 0 and "Re-anchored claims" not in quiet


def test_extract_prompt_version_flag_is_applied_and_reported(tmp_path: Path) -> None:
    seen: list[str] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(json.loads(request.content)["messages"][0]["content"])
        return httpx.Response(200, json=reply(claims_json()))

    code, text = run(["extract", "--config", config_file(tmp_path)], handler)
    code_v1, text_v1 = run(
        ["extract", "--config", config_file(tmp_path), "--prompt-version", "1"], handler
    )
    assert code == code_v1 == 0
    assert "Prompt: claim_extract@2" in text and "Prompt: claim_extract@1" in text_v1
    assert "NUMBERS AND UNITS" in seen[0] and "NUMBERS AND UNITS" not in seen[1]


def test_extract_unknown_prompt_version_is_a_clear_configuration_error(tmp_path: Path) -> None:
    handler = lambda r: httpx.Response(500)  # noqa: E731  (must not be called)
    code, text = run(
        ["extract", "--config", config_file(tmp_path), "--prompt-version", "42"], handler
    )
    assert code == 2 and "Prompt problem" in text and "version 42" in text
