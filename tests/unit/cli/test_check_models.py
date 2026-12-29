"""check_models against a simulated hosted API. SYNTHETIC data."""

import io
import json
from pathlib import Path
from typing import Any

import yaml

import httpx

from meridian.cli.check_models import main

SHIPPED = str(Path(__file__).parents[3] / "config" / "models.gemini.yaml")
KEY = {"GEMINI_API_KEY": "secret-key-value"}


REPLIES: dict[str, dict[str, Any]] = {
    "RawInvestigationPlan": {"prioritized_claims": []},
    "RawClaimPlan": {"questions": []},
    "ExtractedClaims": {"claims": []},
    "ReaderReply": {"passages": []},
    "StanceReply": {"stance": "context"},
    "ContextReply": {"changes_meaning": False, "revised_stance": "context"},
    "RawNumericSpec": {"quantity": "rate", "value": 1.0, "formula": "x"},
    "RawVerdictJustification": {
        "justification": "Supported by verified sources.",
        "missing_information": [],
    },
    "RawAttributionReply": {"attributions": []},
    "RawGeneratedArticle": {"headline": "Headline", "sentences": [], "unknowns": []},
    "RawNeutralityReply": {"issues": []},
    "RawBorderlineReply": {"verdict": "supported", "differences": []},
    "RawClaimGroups": {"groups": []},
    "RawArticleSummary": {"summary": "Summary.", "key_points": []},
    "RawPitch": {
        "subject_line": "Pitch",
        "hook": "Hook.",
        "why_now": "Timely.",
        "pitch_body": "Body.",
        "key_facts": [],
    },
    "RawQuickDraft": {"headline": "Headline", "paragraphs": ["Paragraph [1]."]},
    "RawQuickCheck": {"issues": []},
}


def keywords(node: Any) -> set[str]:
    if isinstance(node, dict):
        return set(node) | {k for v in node.values() for k in keywords(v)}
    if isinstance(node, list):
        return {k for v in node for k in keywords(v)}
    return set()


def server(seen: list[dict[str, Any]], status: int = 200) -> httpx.MockTransport:
    def handle(request: httpx.Request) -> httpx.Response:
        seen.append({"url": str(request.url), **json.loads(request.content)})
        if status != 200:
            return httpx.Response(status, json={"error": {"message": "bad key secret-key-value"}})
        schema = seen[-1]["response_format"]["json_schema"]["schema"]
        content = json.dumps(REPLIES[schema["title"]])
        return httpx.Response(200, json={"choices": [{"message": {"content": content}}]})

    return httpx.MockTransport(handle)


def one_role(tmp_path: Path) -> str:
    """The shipped file without pacing, so the test does not wait."""
    text = Path(SHIPPED).read_text(encoding="utf-8")
    text = text.replace("    requests_per_minute: 10\n", "")
    data = yaml.safe_load(text)
    # One hosted model is enough to check what the adapter sends.
    data["providers"].pop("local", None)
    data["providers"].pop("gemini_flash", None)
    primary = data["roles"]["pitch_news"][:1]
    data["roles"] = {role: primary for role in data["roles"]}
    path = tmp_path / "models.yaml"
    path.write_text(yaml.safe_dump(data), encoding="utf-8")
    return str(path)


def test_the_shipped_hosted_config_sends_what_the_api_expects(tmp_path: Path) -> None:
    seen: list[dict[str, Any]] = []
    out = io.StringIO()
    code = main(["--config", one_role(tmp_path)], transport=server(seen), environ=KEY, out=out)
    assert code == 0, out.getvalue()
    assert out.getvalue().count("accepted the") == len(REPLIES) == len(seen)
    sent = {r["response_format"]["json_schema"]["schema"]["title"] for r in seen}
    assert sent == set(REPLIES)  # the real reply types, not a toy one
    assert not keywords([r["response_format"] for r in seen]) & {"maxItems", "maxLength"}
    assert seen[0]["url"].endswith("/v1beta/openai/chat/completions")
    assert seen[0]["reasoning_effort"] == "minimal" and seen[0]["model"].startswith("gemini")


def test_a_rejected_key_is_reported_and_never_printed(tmp_path: Path) -> None:
    out = io.StringIO()
    code = main(["--config", one_role(tmp_path)], transport=server([], 401), environ=KEY, out=out)
    assert code == 1 and "FAILED" in out.getvalue() and "secret-key-value" not in out.getvalue()


def test_a_missing_key_is_a_config_problem(tmp_path: Path) -> None:
    out = io.StringIO()
    code = main(["--config", SHIPPED], environ={}, out=out)
    assert code == 2 and "GEMINI_API_KEY" in out.getvalue()


def test_only_requested_openai_roles_are_probed() -> None:
    profile = str(Path(SHIPPED).with_name("models.openai.yaml"))
    seen: list[dict[str, Any]] = []
    out = io.StringIO()
    args = ["--config", profile, "--role", "quick_draft", "--role", "quick_check"]
    code = main(args, transport=server(seen), environ={"OPENAI_API_KEY": "test"}, out=out)
    assert code == 0, out.getvalue()
    assert [call["model"] for call in seen] == ["gpt-6.1-terra", "gpt-6-luna"]
    assert main([*args, "--role", "typo"], transport=server(seen), out=out) == 2
    assert len(seen) == 2
