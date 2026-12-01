"""Turn raw model text into validated Pydantic objects.

Models often wrap JSON in code fences or add a sentence before/after it. ``extract_json_text``
finds the first balanced JSON object/array (respecting strings and escapes) and nothing else.
"""

from __future__ import annotations

import json
import re
from typing import Any, TypeVar

from pydantic import BaseModel, ValidationError

from meridian.models.errors import OutputParseError

T = TypeVar("T", bound=BaseModel)

_FENCE = re.compile(r"```(?:json|JSON)?\s*(.*?)```", re.DOTALL)
_THINK_CLOSED = re.compile(r"<think>.*?</think>", re.DOTALL | re.IGNORECASE)
_THINK_OPEN = re.compile(r"<think>.*\Z", re.DOTALL | re.IGNORECASE)  # cut off before closing
_PAIRS = {"{": "}", "[": "]"}


def strip_reasoning(text: str) -> str:
    """Remove ``<think>`` blocks (closed, or unterminated because the output was cut off)."""
    return _THINK_OPEN.sub("", _THINK_CLOSED.sub("", text))


def extract_json_text(text: str) -> str:
    """Return the first balanced JSON object or array found in ``text``.

    Reasoning models (e.g. Qwen3) may emit ``<think>...</think>`` first; that block is removed
    so JSON-looking text inside the reasoning is never mistaken for the answer.
    """
    text = strip_reasoning(text)
    candidates = [m.group(1) for m in _FENCE.finditer(text)] + [text]
    for candidate in candidates:
        found = _first_balanced(candidate)
        if found is not None:
            return found
    raise OutputParseError("no JSON object or array found in model output")


def _first_balanced(text: str) -> str | None:
    for start, char in enumerate(text):
        if char not in _PAIRS:
            continue
        stack: list[str] = []
        in_string = False
        escaped = False
        for index in range(start, len(text)):
            current = text[index]
            if in_string:
                if escaped:
                    escaped = False
                elif current == "\\":
                    escaped = True
                elif current == '"':
                    in_string = False
                continue
            if current == '"':
                in_string = True
            elif current in _PAIRS:
                stack.append(_PAIRS[current])
            elif current in ("}", "]"):
                if not stack or stack.pop() != current:
                    break
                if not stack:
                    return text[start : index + 1]
        # unbalanced from this start; try the next opening bracket
    return None


def parse_structured(text: str, schema: type[T]) -> T:
    """Extract JSON from ``text`` and validate it against ``schema``.

    Raises OutputParseError (not JSON) or pydantic.ValidationError (wrong shape).
    """
    raw = extract_json_text(text)
    try:
        data: Any = json.loads(raw)
    except json.JSONDecodeError as exc:
        raise OutputParseError(f"invalid JSON: {exc.msg} at position {exc.pos}") from exc
    return schema.model_validate(data)


def describe_validation_errors(exc: ValidationError | OutputParseError, limit: int = 8) -> str:
    """Short, model-friendly description of what was wrong (used in repair prompts)."""
    if isinstance(exc, OutputParseError):
        return str(exc)
    lines = []
    for error in exc.errors()[:limit]:
        location = ".".join(str(part) for part in error["loc"]) or "(root)"
        lines.append(f"- {location}: {error['msg']}")
    extra = len(exc.errors()) - limit
    if extra > 0:
        lines.append(f"- ... and {extra} more problems")
    return "\n".join(lines)
