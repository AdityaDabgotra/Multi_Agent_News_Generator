"""A18 Publisher Pitch Agent (privileged: pitches cited articles to target publishers)."""

from __future__ import annotations

import re
from urllib.parse import quote

from meridian.agents.a18_pitcher.schemas import (
    NewsPitch,
    PitchInput,
    PitchOutput,
    PublisherProfile,
    RawPitch,
)
from meridian.agents.base import AgentContext, AgentOutput, BaseAgent
from meridian.models import Message, RouterError
from meridian.prompting import data_text
from meridian.schemas import GeneratedArticle, Usage

PITCH_PROMPT = "pitch_news"
_URL_RE = re.compile(r"https?://\S+|www\.\S+", re.IGNORECASE)


def mailto_uri(email: str | None, subject: str, body: str) -> str | None:
    if not email:
        return None
    return f"mailto:{email}?subject={quote(subject)}&body={quote(body[:1500])}"


def render_pitch_markdown(pitch: NewsPitch, article: GeneratedArticle) -> str:
    """Format a ready-to-send pitch packet as Markdown."""
    lines = [
        f"# Pitch: {pitch.publisher_name} ({pitch.desk})",
        f"- **Subject:** {pitch.subject_line}",
        f"- **Article:** {article.headline} (`{article.genre}`, status `{article.status}`)",
        f"- **Target Email:** {pitch.submission_email or 'n/a'}",
        f"- **Portal URL:** {pitch.portal_url or 'n/a'}",
        "",
        "## Hook",
        pitch.hook,
        "",
        "## Why Now",
        pitch.why_now,
        "",
        "## Pitch",
        pitch.pitch_body,
        "",
        "## Key Points",
    ]
    lines.extend(f"- {fact}" for fact in pitch.key_facts)
    return "\n".join(lines) + "\n"


def _is_quick_draft(article: GeneratedArticle) -> bool:
    return "quick_draft" in article.prompt_versions


def _deterministic_pitch(
    article: GeneratedArticle,
    target: PublisherProfile,
    editor_note: str,
) -> NewsPitch:
    is_quick = _is_quick_draft(article)
    facts = [s.text for s in article.sentences if s.kind in ("claim", "attribution")][:4]
    if not facts:
        facts = [s.text for s in article.sentences[:3]] or [article.headline]
    subject = f"Pitch [{target.desk}]: {article.headline}"[:200]
    if is_quick:
        hook = (
            f"Offering a source-cited {article.genre} draft (not independently verified) "
            f"for {target.name}: {article.headline}."
        )[:400]
        why_now = (
            "Prepared from the cited sources and ready for editorial review and fact-checking "
            "before publication."
        )[:400]
        closing = (
            f"Full draft ({len(article.sentences)} paragraph(s), not independently verified) "
            f"is ready for your {target.tone} desk."
        )
    else:
        hook = (
            f"Offering a source-cited {article.genre} piece for {target.name}: {article.headline}."
        )[:400]
        why_now = (
            f"Every factual sentence cites its source; unconfirmed claims are marked as such "
            f"(editorial status: {article.status})."
        )[:400]
        closing = (
            f"Full cited draft ({len(article.sentences)} cited sentences) "
            f"is ready for your {target.tone} desk."
        )
    note_line = f"\n\nAngle note: {editor_note.strip()}" if editor_note.strip() else ""
    body = (
        f"Hello {target.desk} editors,\n\n"
        f"{hook} {why_now}\n\n"
        f"Key points:\n"
        + "\n".join(f"- {f}" for f in facts)
        + note_line
        + f"\n\n{closing}"
    )
    words = len(body.split())
    return NewsPitch(
        publisher_id=target.publisher_id,
        publisher_name=target.name,
        desk=target.desk,
        subject_line=subject,
        hook=hook,
        why_now=why_now,
        pitch_body=body[:4000],
        key_facts=[f[:220] for f in facts],
        word_count=max(1, words),
        submission_email=target.submission_email,
        portal_url=target.portal_url,
        mailto_link=mailto_uri(target.submission_email, subject, body),
        pitch_source="deterministic",
    )


def _validate_llm_pitch(
    raw: RawPitch,
    article: GeneratedArticle,
    target: PublisherProfile,
    allowed_urls: set[str],
) -> NewsPitch | None:
    subject = " ".join(raw.subject_line.split())[:200]
    hook = " ".join(raw.hook.split())[:400]
    why_now = " ".join(raw.why_now.split())[:400]
    body = raw.pitch_body.strip()
    if len(subject) < 5 or len(hook) < 5 or len(why_now) < 5 or len(body) < 20:
        return None
    for url in _URL_RE.findall(body):
        if url.rstrip(".,)") not in allowed_urls:
            return None
    words = body.split()
    if len(words) > target.max_words + 40:
        body = " ".join(words[: target.max_words])
        words = body.split()
    facts = [" ".join(f.split())[:220] for f in raw.key_facts if f.strip()][:6]
    if not facts:
        facts = [s.text[:220] for s in article.sentences[:3]]
    return NewsPitch(
        publisher_id=target.publisher_id,
        publisher_name=target.name,
        desk=target.desk,
        subject_line=subject,
        hook=hook,
        why_now=why_now,
        pitch_body=body[:4000],
        key_facts=facts,
        word_count=max(1, len(words)),
        submission_email=target.submission_email,
        portal_url=target.portal_url,
        mailto_link=mailto_uri(target.submission_email, subject, body),
        pitch_source="llm",
    )


class PublisherPitchAgent(BaseAgent[PitchInput, PitchOutput]):
    agent_id = "A18"
    agent_version = "0.1.0"
    quarantined = False

    async def run(self, inp: PitchInput, ctx: AgentContext) -> AgentOutput[PitchOutput]:
        pitches: list[NewsPitch] = []
        warnings: list[str] = []
        usage = Usage()
        allowed_urls = set(inp.source_urls)
        for target in inp.targets:
            if target.portal_url:
                allowed_urls.add(target.portal_url)

        is_quick = _is_quick_draft(inp.article)
        limit = 800 if is_quick else 250
        sentences = [data_text(s.text, limit=limit) for s in inp.article.sentences[:12]]

        for target in inp.targets:
            if inp.deterministic_only or not ctx.router.has_role(PITCH_PROMPT):
                pitches.append(_deterministic_pitch(inp.article, target, inp.editor_note))
                continue
            rendered = ctx.prompts.render(
                PITCH_PROMPT,
                publisher_name=target.name,
                desk=target.desk,
                tone=target.tone,
                max_words=target.max_words,
                is_quick=is_quick,
                headline=data_text(inp.article.headline, limit=200),
                genre=inp.article.genre,
                status="draft (not independently verified)" if is_quick else inp.article.status,
                sentences=sentences,
                editor_note=data_text(inp.editor_note, limit=300) if inp.editor_note else "",
            )
            try:
                reply = await ctx.router.complete(
                    rendered.model_role,
                    [Message("system", rendered.system), Message("user", rendered.user)],
                    RawPitch,
                    ctx.governor,
                    max_tokens=800,
                )
                usage = usage.plus(reply.usage)
                if reply.repairs:
                    warnings.append(f"pitch_news needed {reply.repairs} repair attempt(s)")
                validated = _validate_llm_pitch(reply.value, inp.article, target, allowed_urls)
                if validated is not None:
                    pitches.append(validated)
                else:
                    warnings.append(
                        f"LLM pitch for {target.publisher_id} failed validation; used template"
                    )
                    pitches.append(_deterministic_pitch(inp.article, target, inp.editor_note))
            except RouterError as exc:
                warnings.append(
                    f"pitch_news failed ({exc.code.value}) for {target.publisher_id}; used template"
                )
                pitches.append(_deterministic_pitch(inp.article, target, inp.editor_note))

        return AgentOutput(
            output=PitchOutput(pitches=pitches, warnings=warnings),
            usage=usage,
            summary=f"Prepared {len(pitches)} editorial pitch(es).",
            warnings=warnings,
            output_refs={"article_ids": [inp.article.article_id]},
        )
