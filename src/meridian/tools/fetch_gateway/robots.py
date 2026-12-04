"""robots.txt (RFC 9309): parsing and matching, written for safety rather than the stdlib parser.

Why not ``urllib.robotparser``: it does not implement the ``*`` and ``$`` path wildcards that real
sites rely on, so it would fetch pages the site disallowed. This parser implements:

* groups: consecutive ``User-agent`` lines share the rules that follow;
* group choice: the group naming our product token (case-insensitive, any ``/version`` ignored);
  otherwise the ``*`` group; groups naming the same agent are merged; no group means allowed;
* rule choice: the longest matching pattern wins, ``Allow`` wins a tie;
* patterns: ``*`` matches any run of characters, a trailing ``$`` anchors the end; percent-escape
  hex digits are compared case-insensitively; an empty ``Disallow`` allows everything;
* ``Crawl-delay`` (non-standard but widely used) is parsed per group.

Hardening: matching uses a linear piece-by-piece search (no regular expressions, so no catastrophic
backtracking), and at most ``MAX_RULES`` rules are read from a file.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field

MAX_RULES = 10_000
_PERCENT = re.compile(r"%[0-9a-fA-F]{2}")


def _norm(text: str) -> str:
    return _PERCENT.sub(lambda m: m.group().upper(), text)


def _matches(pattern: str, text: str) -> bool:
    anchored = pattern.endswith("$")
    if anchored:
        pattern = pattern[:-1]
    pieces = pattern.split("*")
    if len(pieces) == 1:
        return text == pieces[0] if anchored else text.startswith(pieces[0])
    if not text.startswith(pieces[0]):
        return False
    position = len(pieces[0])
    for piece in pieces[1:-1]:
        found = text.find(piece, position)
        if found < 0:
            return False
        position = found + len(piece)
    last = pieces[-1]
    if anchored:
        return len(text) - len(last) >= position and text.endswith(last)
    return text.find(last, position) >= 0


@dataclass
class _Group:
    agents: list[str] = field(default_factory=list)
    rules: list[tuple[bool, str]] = field(default_factory=list)  # (is_allow, pattern)
    crawl_delay: float | None = None


@dataclass(frozen=True)
class RobotsRules:
    """The rules that apply to us, already selected from the file."""

    rules: tuple[tuple[bool, str], ...] = ()
    crawl_delay: float | None = None
    disallow_everything: bool = False  # used when robots.txt could not be fetched (5xx, network)

    def allowed(self, path_and_query: str) -> bool:
        if self.disallow_everything:
            return False
        target = _norm(path_and_query or "/")
        best_length = -1
        best_allow = True
        for is_allow, pattern in self.rules:
            if _matches(pattern, target):
                length = len(pattern)
                if length > best_length or (length == best_length and is_allow):
                    best_length, best_allow = length, is_allow
        return best_allow


ALLOW_ALL = RobotsRules()
DISALLOW_ALL = RobotsRules(disallow_everything=True)


def parse_robots(text: str, product_token: str) -> RobotsRules:
    """Parse ``text`` and return the rules that apply to ``product_token``. Never raises."""
    token = product_token.strip().lower()
    groups: list[_Group] = []
    current: _Group | None = None
    last_was_agent = False
    rule_count = 0
    for raw_line in text.lstrip("\ufeff").splitlines():
        line = raw_line.split("#", 1)[0].strip()
        field_name, separator, value = line.partition(":")
        if not separator:
            continue
        name, value = field_name.strip().lower(), value.strip()
        if name == "user-agent":
            if current is None or not last_was_agent:
                current = _Group()
                groups.append(current)
            current.agents.append(value.split("/", 1)[0].strip().lower())
            last_was_agent = True
            continue
        last_was_agent = False
        if current is None:
            continue
        if name in ("allow", "disallow"):
            rule_count += 1
            if rule_count > MAX_RULES:
                break
            if value:  # an empty Disallow (or Allow) adds no restriction
                current.rules.append((name == "allow", _norm(value)))
        elif name == "crawl-delay":
            try:
                delay = float(value)
            except ValueError:
                continue
            if delay >= 0:
                current.crawl_delay = delay
    chosen = [g for g in groups if token in g.agents] or [g for g in groups if "*" in g.agents]
    if not chosen:
        return ALLOW_ALL
    rules = tuple(rule for group in chosen for rule in group.rules)
    delays = [g.crawl_delay for g in chosen if g.crawl_delay is not None]
    return RobotsRules(rules=rules, crawl_delay=max(delays) if delays else None)
