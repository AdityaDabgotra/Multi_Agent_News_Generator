from pathlib import Path

from meridian.core import load_dotenv
from meridian.core.envfile import parse_env_text


def test_parses_comments_quotes_export_and_bom() -> None:
    text = (
        "\ufeff# keys\n"
        "GEMINI_API_KEY=abc123\n"
        'export TAVILY_API_KEY = "tv ly"\n'
        "NOTE='a # b'\n"
        "PLAIN=value # trailing comment\n"
        "1BAD=x\n"
        "no equals sign\n"
        "EMPTY=\n"
    )
    assert parse_env_text(text) == {
        "GEMINI_API_KEY": "abc123",
        "TAVILY_API_KEY": "tv ly",
        "NOTE": "a # b",
        "PLAIN": "value",
        "EMPTY": "",
    }


def test_the_file_fills_missing_variables_but_never_overrides_the_terminal(tmp_path: Path) -> None:
    file = tmp_path / ".env"
    file.write_text("A=from-file\nB=from-file\nC=\n", encoding="utf-8")
    env = {"A": "from-terminal"}
    assert load_dotenv(file, environ=env) == ["B"]
    assert env == {"A": "from-terminal", "B": "from-file"}


def test_a_missing_file_or_the_disable_switch_changes_nothing(tmp_path: Path) -> None:
    assert load_dotenv(tmp_path / "nope.env", environ={}) == []
    file = tmp_path / ".env"
    file.write_text("A=1\n", encoding="utf-8")
    env = {"MERIDIAN_DISABLE_DOTENV": "1"}
    assert load_dotenv(file, environ=env) == []
    assert "A" not in env


def test_a_custom_file_can_be_named_by_variable(tmp_path: Path) -> None:
    file = tmp_path / "keys.env"
    file.write_text("A=1\n", encoding="utf-8")
    env = {"MERIDIAN_ENV_FILE": str(file)}
    assert load_dotenv(environ=env) == ["A"]
