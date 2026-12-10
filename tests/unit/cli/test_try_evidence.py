# ruff: noqa: E501
"""try_evidence with a simulated Ollama server and a stored SYNTHETIC snapshot."""

import io
import json
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import httpx

from meridian.cli.try_evidence import main
from meridian.evidence import FileSnapshotStore, build_snapshot

CONFIG = """
providers:
  local: {kind: ollama, base_url: "http://localhost:11434"}
roles:
  reader_extract:   [{provider: local, model: "test-model", family: fam}]
  evidence_stance:  [{provider: local, model: "test-model", family: fam}]
  evidence_context: [{provider: local, model: "test-model", family: fam}]
router: {retry_base_delay_s: 0, retry_jitter_s: 0, retry_max_attempts: 2, max_repairs: 1}
"""
P1 = "The Northern Reserve Bank raised its benchmark rate by 25 basis points on Tuesday, according to a statement."
DOC = "Rates headline\n\n" + P1 + "\n\nSubscribe to our newsletter."
CLAIM = "The Northern Reserve Bank raised its benchmark rate by 25 basis points."


def reply(text: str) -> dict[str, Any]:
    return {
        "model": "test-model",
        "message": {"role": "assistant", "content": text},
        "prompt_eval_count": 10,
        "eval_count": 5,
    }


def setup(tmp_path: Path) -> tuple[str, str]:
    config = tmp_path / "models.yaml"
    config.write_text(CONFIG, encoding="utf-8")
    store = FileSnapshotStore(tmp_path / "snaps")
    snapshot, text = build_snapshot(
        url="https://news.example/r",
        final_url="https://news.example/r",
        retrieved_at=datetime(2026, 12, 8, tzinfo=UTC),
        text=DOC,
        extraction_method="trafilatura",
        extraction_quality=1.0,
        tool="test",
    )
    store.put(snapshot, text)
    return str(config), str(snapshot.snapshot_id)


def serve(replies: list[str]) -> Any:
    queue = list(replies)
    return lambda request: httpx.Response(200, json=reply(queue.pop(0)))


def run(argv: list[str], handler: Any) -> tuple[int, str]:
    out = io.StringIO()
    code = main(argv, transport=httpx.MockTransport(handler), out=out)
    return code, out.getvalue()


def args(tmp_path: Path, config: str, snapshot_id: str, *extra: str) -> list[str]:
    return [
        "--snapshot-id",
        snapshot_id,
        "--claim",
        CLAIM,
        "--config",
        config,
        "--store-dir",
        str(tmp_path / "snaps"),
        *extra,
    ]


def test_prints_passages_evidence_and_usage(tmp_path: Path) -> None:
    config, snapshot_id = setup(tmp_path)
    stance = json.dumps({"stance": "supports", "quote": P1[:80], "directness": "primary"})
    ctx = json.dumps({"changes_meaning": False, "reason": "", "revised_stance": "supports"})
    code, text = run(
        args(tmp_path, config, snapshot_id),
        serve(
            [
                json.dumps(
                    {"passages": [P1, "A made up sentence that is not in the page at all."]}
                ),
                stance,
                ctx,
            ]
        ),
    )
    assert code == 0, text
    assert (
        "passage 1" in text and "stance=supports" in text and "directness=direct_secondary" in text
    )
    assert "directness lowered" in text and "Usage: calls=3" in text
    assert "A made up sentence" not in text


def test_a_page_without_verbatim_passages_gives_no_evidence(tmp_path: Path) -> None:
    config, snapshot_id = setup(tmp_path)
    code, text = run(
        args(tmp_path, config, snapshot_id),
        serve([json.dumps({"passages": ["Invented text that the page never contains."]})]),
    )
    assert code == 0 and "No verbatim passage was found" in text


def test_missing_roles_in_the_config_are_a_configuration_problem(tmp_path: Path) -> None:
    config, snapshot_id = setup(tmp_path)
    (tmp_path / "models.yaml").write_text(
        CONFIG.replace(
            '  evidence_context: [{provider: local, model: "test-model", family: fam}]\n', ""
        ),
        encoding="utf-8",
    )
    code, text = run(args(tmp_path, config, snapshot_id), serve([]))
    assert code == 2 and "evidence_context" in text


def test_server_down_fails_with_a_message(tmp_path: Path) -> None:
    config, snapshot_id = setup(tmp_path)

    def refuse(request: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError("refused")

    code, text = run(args(tmp_path, config, snapshot_id), refuse)
    assert code == 1 and "Reader failed" in text


def test_a_bad_claim_or_unknown_snapshot_is_an_input_problem(tmp_path: Path) -> None:
    config, snapshot_id = setup(tmp_path)
    code, text = run(
        [
            "--snapshot-id",
            snapshot_id,
            "--claim",
            "short",
            "--config",
            config,
            "--store-dir",
            str(tmp_path / "snaps"),
        ],
        serve([]),
    )
    assert code == 2 and "10 to 600" in text
    code, text = run(
        [
            "--snapshot-id",
            "00000000-0000-7000-8000-000000000000",
            "--claim",
            CLAIM,
            "--config",
            config,
            "--store-dir",
            str(tmp_path / "snaps"),
        ],
        serve([]),
    )
    assert code == 2 and "Snapshot problem" in text


def test_stance_version_can_be_chosen_on_the_command_line(tmp_path: Path) -> None:
    config, snapshot_id = setup(tmp_path)
    systems: list[str] = []
    replies = [json.dumps({"passages": [P1]}), json.dumps({"stance": "irrelevant"})]

    def handler(request: httpx.Request) -> httpx.Response:
        body = json.loads(request.content)
        systems.append(body["messages"][0]["content"])
        return httpx.Response(200, json=reply(replies.pop(0)))

    code, _ = run(args(tmp_path, config, snapshot_id, "--stance-version", "3"), handler)
    assert code == 0 and "Step 1" in systems[1]
