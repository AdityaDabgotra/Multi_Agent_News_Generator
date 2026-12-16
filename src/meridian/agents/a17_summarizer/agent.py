"""A17 News Summarizer (quarantined: summarizes untrusted discovered news safely)."""

from __future__ import annotations

import re

from meridian.agents.a17_summarizer.schemas import (
    RawArticleSummary,
    SummarizeInput,
    SummarizeOutput,
)
from meridian.agents.base import AgentContext, AgentOutput, BaseAgent
from meridian.evidence.quotes import sentence_spans
from meridian.models import Message, RouterError
from meridian.prompting import data_text
from meridian.schemas import Usage

SUMMARIZE_PROMPT = "summarize_article"

_BYLINE_RE = re.compile(
    r"^(?:By|Author:|Reported by)[ \t]+([A-Z][A-Za-z.'-]+(?:[ \t]+[A-Z][A-Za-z.'-]+){0,3})\b",
    re.MULTILINE,
)


def extract_byline_author(text: str) -> str | None:
    """Conservatively extract an explicit byline author from the opening lines of an article."""
    head = "\n".join(text.splitlines()[:8])
    match = _BYLINE_RE.search(head)
    if match:
        return " ".join(match.group(1).split())[:120]
    return None


def deterministic_summary(text: str, *, max_points: int = 4) -> tuple[str, list[str]]:
    """Extractive fallback summary from the opening sentences of the article."""
    spans = sentence_spans(text)
    sentences = [
        " ".join(text[start:end].split())
        for start, end in spans
        if len(text[start:end].strip()) >= 20
    ]
    if not sentences:
        clipped = " ".join(text.split())[:500] or "No extractable content."
        return clipped, [clipped[:200]]
    summary = " ".join(sentences[:3])[:700]
    points = [s[:200] for s in sentences[:max_points]]
    return summary, points


class NewsSummarizerAgent(BaseAgent[SummarizeInput, SummarizeOutput]):
    agent_id = "A17"
    agent_version = "0.1.0"
    quarantined = True

    async def run(self, inp: SummarizeInput, ctx: AgentContext) -> AgentOutput[SummarizeOutput]:
        byline_author = inp.author or extract_byline_author(inp.article_text)
        pub_str = inp.published_at.date().isoformat() if inp.published_at else None

        if inp.deterministic_only or not ctx.router.has_role(SUMMARIZE_PROMPT):
            summary, points = deterministic_summary(inp.article_text, max_points=inp.max_points)
            return AgentOutput(
                output=SummarizeOutput(
                    article_id=inp.article_id,
                    summary=summary,
                    key_points=points,
                    detected_author=byline_author,
                    detected_published_date=pub_str,
                    summary_source="deterministic",
                ),
                usage=Usage(),
                summary=f"Extractive summary ({len(points)} key point(s)).",
                output_refs={"article_ids": [inp.article_id]},
            )

        rendered = ctx.prompts.render(
            SUMMARIZE_PROMPT,
            max_points=inp.max_points,
            title=data_text(inp.title, limit=200),
            author=data_text(byline_author or "unknown", limit=120),
            published=pub_str or "unknown",
            article_text=inp.article_text,
            doc_id=str(inp.article_id),
            source_url=inp.url or "discovered_article",
        )
        warnings: list[str] = []
        usage = Usage()
        try:
            reply = await ctx.router.complete(
                rendered.model_role,
                [Message("system", rendered.system), Message("user", rendered.user)],
                RawArticleSummary,
                ctx.governor,
                max_tokens=700,
            )
            usage = reply.usage
            if reply.repairs:
                warnings.append(f"summarize_article needed {reply.repairs} repair attempt(s)")
            cleaned_summary = " ".join(reply.value.summary.split())[:1000]
            cleaned_points = [
                " ".join(p.split())[:220] for p in reply.value.key_points if p.strip()
            ][: inp.max_points]
            if cleaned_summary:
                author = byline_author or (
                    " ".join(reply.value.author_in_text.split())[:120]
                    if reply.value.author_in_text
                    else None
                )
                pub = pub_str or (
                    " ".join(reply.value.published_date_in_text.split())[:40]
                    if reply.value.published_date_in_text
                    else None
                )
                return AgentOutput(
                    output=SummarizeOutput(
                        article_id=inp.article_id,
                        summary=cleaned_summary,
                        key_points=cleaned_points,
                        detected_author=author,
                        detected_published_date=pub,
                        summary_source="llm",
                    ),
                    usage=usage,
                    summary=f"Summarized article with {len(cleaned_points)} key point(s).",
                    warnings=warnings,
                    output_refs={"article_ids": [inp.article_id]},
                )
            warnings.append("summarize_article returned empty summary; used extractive fallback")
        except RouterError as exc:
            warnings.append(
                f"summarize_article failed ({exc.code.value}); used extractive fallback"
            )

        summary, points = deterministic_summary(inp.article_text, max_points=inp.max_points)
        return AgentOutput(
            output=SummarizeOutput(
                article_id=inp.article_id,
                summary=summary,
                key_points=points,
                detected_author=byline_author,
                detected_published_date=pub_str,
                summary_source="deterministic",
            ),
            usage=usage,
            summary=f"Extractive fallback summary ({len(points)} key point(s)).",
            warnings=warnings,
            output_refs={"article_ids": [inp.article_id]},
        )
