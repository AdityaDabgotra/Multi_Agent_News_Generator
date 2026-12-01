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
