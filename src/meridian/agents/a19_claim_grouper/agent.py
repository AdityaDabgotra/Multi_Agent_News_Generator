"""A19 Claim Grouper: find claims that state the same fact, so it is verified once.

The model only proposes groups of numbers. Code decides whether two claims may be merged:
a model (or text planted in a page) must not fold "cut by 50" into "raised by 50". A merge
only removes a duplicate claim; it never adds evidence to the claim that is kept.
"""

from __future__ import annotations

import re
from uuid import UUID

from meridian.agents.a19_claim_grouper.schemas import GroupInput, GroupOutput, RawClaimGroups
from meridian.agents.base import AgentContext, AgentOutput, BaseAgent
from meridian.evidence.numbers import extract_numbers, strip_dates
from meridian.models import Message, RouterError
from meridian.prompting import data_text
from meridian.schemas import Claim, Usage

GROUP_PROMPT = "group_claims"
GROUP_ROLE = "claim_group"

_UP = re.compile(r"\b(rais\w+|hik\w+|increas\w+|rose|ris\w+|grew|gain\w*|higher|up)\b", re.I)
_DOWN = re.compile(
    r"\b(cut\w*|lower\w*|reduc\w+|decreas\w+|fell|fall\w*|drop\w*|declin\w+|narrow\w+|down)\b",
    re.I,
)
_NOT = re.compile(r"\b(no|not|never|unchanged|denied|denies)\b|n't\b", re.I)
# A second statement tacked on ("... and retained its stance"). The model grouped such a
# claim with a plain one on a real run, which silently dropped the second fact.
_SECOND_CLAUSE = re.compile(
    r"\b(?:and|but|while)\s+(?:also\s+)?(?:\w+ed|kept|held|left|said)\b"
    r"|,\s+(?:retaining|keeping|maintaining|leaving|holding|signalling|signaling)\b",
    re.I,
)
_MONTH = re.compile(
    r"\b(January|February|March|April|May|June|July|August|September|October|November|December)\b"
)


def _date_parts(text: str) -> set[str]:
    numbers = set(extract_numbers(text)) - set(extract_numbers(strip_dates(text)))
    return numbers | set(_MONTH.findall(text))


def shares_topic_word(topic: str, claim: str) -> bool:
    """A claim using one of the topic's own words is never dropped as off topic."""
    words = {w for w in re.findall(r"[a-z0-9]{3,}", topic.casefold())}
    return bool(words & set(re.findall(r"[a-z0-9]{3,}", claim.casefold())))


def may_merge(a: Claim, b: Claim) -> bool:
    """Same figures, direction, negation and clause shape, and no conflicting date."""
    if set(extract_numbers(strip_dates(a.text))) != set(extract_numbers(strip_dates(b.text))):
        return False
    for pattern in (_UP, _DOWN, _NOT, _SECOND_CLAUSE):
        if bool(pattern.search(a.text)) != bool(pattern.search(b.text)):
            return False
    first, second = _date_parts(a.text), _date_parts(b.text)
    return first <= second or second <= first


class ClaimGrouperAgent(BaseAgent[GroupInput, GroupOutput]):
    agent_id = "A19"
    agent_version = "0.1.0"
    quarantined = True  # claim text comes from untrusted pages

    async def run(self, inp: GroupInput, ctx: AgentContext) -> AgentOutput[GroupOutput]:
        listing = "\n".join(f"{i}. {data_text(c.text)}" for i, c in enumerate(inp.claims, 1))
        rendered = ctx.prompts.render(GROUP_PROMPT, claims=listing, topic=data_text(inp.topic))
        merged: dict[UUID, UUID] = {}
        warnings: list[str] = []
        usage = Usage()
        off_topic: list[UUID] = []
        try:
            reply = await ctx.router.complete(
                rendered.model_role,
                [Message("system", rendered.system), Message("user", rendered.user)],
                RawClaimGroups,
                ctx.governor,
                max_tokens=600,
            )
        except RouterError as exc:
            warnings.append(f"duplicate claims were not merged ({exc.code.value})")
        else:
            usage = reply.usage
            used: set[int] = set()
            proposed = 0
            for n in dict.fromkeys(reply.value.off_topic):
                if not inp.topic or not 0 < n <= len(inp.claims):
                    continue
                claim = inp.claims[n - 1]
                if not shares_topic_word(inp.topic, claim.text):
                    off_topic.append(claim.claim_id)
                    used.add(n)
            if len(off_topic) == len(inp.claims):  # an empty draft helps nobody
                off_topic, used = [], set()
                warnings.append("model called every claim off topic; none were dropped")
            for group in reply.value.groups:
                members = [
                    n for n in dict.fromkeys(group) if 0 < n <= len(inp.claims) and n not in used
                ]
                if len(members) < 2:
                    continue
                proposed += 1
                # Keep the shortest wording: the fewest extra details left to corroborate.
                keep_at = min(members, key=lambda n: (len(inp.claims[n - 1].text.split()), n))
                keep = inp.claims[keep_at - 1]
                used.add(keep_at)
                for n in members:
                    other = inp.claims[n - 1]
                    if n != keep_at and may_merge(keep, other):
                        merged[other.claim_id] = keep.claim_id
                        used.add(n)
                    elif n != keep_at:
                        warnings.append(
                            f'kept separate, figures or wording conflict: "{other.text}" '
                            f'and "{keep.text}"'
                        )
            # Always said, so that "nothing merged" can be told apart from "never checked".
            warnings.append(
                f"duplicate check: {len(inp.claims)} claims, model proposed {proposed} "
                f"group(s), merged {len(merged)}"
            )
        return AgentOutput(
            output=GroupOutput(merged_into=merged, off_topic=off_topic),
            usage=usage,
            summary=f"Merged {len(merged)} duplicate claim(s).",
            warnings=warnings,
            output_refs={"claim_ids": [*merged, *off_topic]},
        )
