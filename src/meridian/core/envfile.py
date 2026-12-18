"""Read a ``.env`` file into the process environment, so keys need not be typed per terminal.

The file is KEY=VALUE lines (``#`` comments, optional ``export``, optional quotes). A variable
already set in the terminal wins over the file, so a one-off override still works. Values are
never printed or logged.
"""

from __future__ import annotations

import os
from collections.abc import MutableMapping
from pathlib import Path

DISABLE_VAR = "MERIDIAN_DISABLE_DOTENV"  # set by the test suite so a real .env cannot leak in
FILE_VAR = "MERIDIAN_ENV_FILE"  # optional path to a different file


def parse_env_text(text: str) -> dict[str, str]:
    values: dict[str, str] = {}
    for raw in text.lstrip("\ufeff").splitlines():
        line = raw.strip()
        if not line or line.startswith("#"):
            continue
        if line.startswith("export "):
            line = line[len("export ") :].lstrip()
        name, sep, value = line.partition("=")
        name, value = name.strip(), value.strip()
        if not sep or not name.replace("_", "").isalnum() or name[0].isdigit():
            continue
        if len(value) >= 2 and value[0] == value[-1] and value[0] in "\"'":
            value = value[1:-1]
        else:
            value = value.split(" #", 1)[0].rstrip()  # an inline comment on an unquoted value
        values[name] = value
    return values


def load_dotenv(
    path: str | Path | None = None, *, environ: MutableMapping[str, str] | None = None
) -> list[str]:
    """Fill ``environ`` from the file; returns the names it set. Never overwrites a set variable."""
    env = os.environ if environ is None else environ
    if env.get(DISABLE_VAR):
        return []
    file = Path(path or env.get(FILE_VAR) or ".env")
    try:
        text = file.read_text(encoding="utf-8")
    except (FileNotFoundError, IsADirectoryError, PermissionError):
        return []
    loaded: list[str] = []
    for name, value in parse_env_text(text).items():
        if name not in env and value != "":
            env[name] = value
            loaded.append(name)
    return loaded
