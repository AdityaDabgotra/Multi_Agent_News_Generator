"""Passage reader: the QUARANTINED half of A04 (reads untrusted page text, has NO tools).

Given one stored document and one question, the model proposes passages. The model's output is
never trusted: a passage survives only if it occurs verbatim in the document (located by
``locate_quote``; the stored passage is the document's own text, not the model's copy), is not
longer than an evidence excerpt may be, is not a near-duplicate of one already kept. There is no
sentence anchoring here (unlike A03): evidence must be what the page says, word for word.
"""

from __future__ import annotations

import re
from collections import Counter

from meridian.agents.a04_reader.chunking import split_chunks
from meridian.agents.a04_reader.schemas import (
    MAX_PASSAGE_CHARS,
    CandidatePassage,
    DroppedPassage,
    ReaderInput,
    ReaderOutput,
    ReaderReply,
)
from meridian.agents.base import AgentContext, AgentOutput, BaseAgent
from meridian.evidence import locate_quote
from meridian.models import Message
from meridian.prompting import sanitize_text
from meridian.schemas import Usage

PROMPT_NAME = "reader_extract"
MIN_PASSAGE_WORDS = 4
DETAIL_LIMIT = 200
_WORD = re.compile(r"\w+", re.UNICODE)


def data_text(text: str, limit: int = 600) -> str:
    """Text that goes into a prompt as DATA: control characters and angle brackets removed."""
    cleaned = sanitize_text(text, max_chars=limit)
    return " ".join(cleaned.replace("<", "(").replace(">", ")").split())


def relevance(passage: str, question: str) -> float:
    """Share of the question's distinct words (3+ letters) that occur in the passage."""
    wanted = {w.casefold() for w in _WORD.findall(question) if len(w) >= 3}
    if not wanted:
        return 0.0
    present = {w.casefold() for w in _WORD.findall(passage)}
    return round(len(wanted & present) / len(wanted), 4)


def _overlap(a: tuple[int, int], b: tuple[int, int]) -> float:
    shared = min(a[1], b[1]) - max(a[0], b[0])
    return max(0, shared) / min(a[1] - a[0], b[1] - b[0])


class PassageReaderAgent(BaseAgent[ReaderInput, ReaderOutput]):
    agent_id = "A04"
    agent_version = "0.1.0"
    quarantined = True

    async def run(self, inp: ReaderInput, ctx: AgentContext) -> AgentOutput[ReaderOutput]:
        chunks = split_chunks(inp.text, inp.max_chunk_chars)
        read = chunks[: inp.max_chunks]
        dropped: Counter[str] = Counter()
        details: list[DroppedPassage] = []
        found: list[tuple[int, int, float]] = []
        usage = Usage()
        repairs = 0
        question = data_text(inp.question)

        for chunk_start, chunk_end in read:
            chunk = inp.text[chunk_start:chunk_end]
            rendered = ctx.prompts.render(
                PROMPT_NAME,
                version=inp.prompt_version,
                max_passages=inp.max_passages,
                question=question,
                document=chunk,
                document_id=str(inp.snapshot_id),
                source_url=inp.source_url,
            )
            result = await ctx.router.complete(
                rendered.model_role,
                [Message("system", rendered.system), Message("user", rendered.user)],
                ReaderReply,
                ctx.governor,
                max_tokens=1500,
            )
            usage = usage.plus(result.usage)
            repairs += result.repairs
            for proposed in result.value.passages:
                self._check(proposed, chunk, chunk_start, question, found, dropped, details)

        found.sort(key=lambda item: (-item[2], item[0]))
        kept = sorted(found[: inp.max_passages])
        for _start, _end, _score in found[inp.max_passages :]:
            dropped["over_limit"] += 1
        passages = [
            CandidatePassage(start=start, end=end, text=inp.text[start:end], relevance=score)
            for start, end, score in kept
        ]
        warnings = [f"dropped {n} passage(s): {reason}" for reason, n in sorted(dropped.items())]
        if len(chunks) > len(read):
            warnings.append(
                f"the document has {len(chunks)} parts but only the first {len(read)} were read"
            )
        if repairs:
            warnings.append(f"model output needed {repairs} repair attempt(s)")
        return AgentOutput(
            output=ReaderOutput(
                passages=passages,
                dropped=dict(+dropped),
                dropped_details=details,
                chunks_total=len(chunks),
                chunks_read=len(read),
            ),
            usage=usage,
            summary=f"Found {len(passages)} verbatim passage(s) in {len(read)} part(s).",
            warnings=warnings,
            status="partial" if len(chunks) > len(read) else "ok",
        )

    @staticmethod
    def _check(
        proposed: str,
        chunk: str,
        chunk_start: int,
        question: str,
        found: list[tuple[int, int, float]],
        dropped: Counter[str],
        details: list[DroppedPassage],
    ) -> None:
        def drop(reason: str) -> None:
            dropped[reason] += 1
            details.append(DroppedPassage(reason=reason, text=proposed[:DETAIL_LIMIT]))

        if len(_WORD.findall(proposed)) < MIN_PASSAGE_WORDS:
            drop("too_short")
            return
        span = locate_quote(chunk, proposed)
        if span is None:
            drop("not_verbatim")
            return
        absolute = (chunk_start + span[0], chunk_start + span[1])
        if absolute[1] - absolute[0] > MAX_PASSAGE_CHARS:
            drop("too_long")
            return
        if any(_overlap(absolute, (s, e)) > 0.5 for s, e, _ in found):
            drop("duplicate")
            return
        found.append((absolute[0], absolute[1], relevance(chunk[span[0] : span[1]], question)))
