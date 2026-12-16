"""A06 Provenance Analyst (quarantined: extracts verified attributions and builds origin groups)."""

from __future__ import annotations

from collections import Counter
from typing import Literal
from uuid import NAMESPACE_URL, UUID, uuid5

from meridian.agents.a06_provenance.schemas import (
    ProvenanceDocInput,
    ProvenanceGroup,
    ProvenanceInput,
    ProvenanceOutput,
    RawAttributionReply,
    VerifiedAttribution,
)
from meridian.agents.base import AgentContext, AgentOutput, BaseAgent
from meridian.evidence.attribution import (
    cited_outlets,
    outlet_of_domain,
    paragraph_of,
    shared_speaker,
)
from meridian.evidence.lineage import LineagePolicy, SourceDocument, analyze_lineage
from meridian.evidence.quotes import locate_quote
from meridian.models import Message, RouterError
from meridian.schemas import Usage

ATTRIBUTION_PROMPT = "attribution_extract"
MAX_DOC_CHARS_FOR_LLM = 4_000
MAX_ATTRIBUTIONS_PER_DOC = 6


def _normalize_target(name: str) -> str:
    return " ".join(name.lower().split())


def _rule_labels(doc: ProvenanceDocInput, *, allow_speaker: bool) -> set[str]:
    own = outlet_of_domain(doc.domain)
    paragraphs = [paragraph_of(doc.text, q) for q in doc.quotes if q]
    outlets = cited_outlets(doc.text, paragraphs)
    labels = {f"cites {o}" for o in outlets if o != own}
    if own:
        labels.add(f"cites {own}")
    if allow_speaker and doc.quotes:
        speaker = shared_speaker(doc.quotes)
        if speaker:
            labels.add(f"statement by {speaker}")
    return labels


def _passage_for_llm(doc: ProvenanceDocInput) -> str:
    if doc.quotes:
        paragraphs = [paragraph_of(doc.text, q) for q in doc.quotes if q]
        joined = "\n\n".join(p for p in paragraphs if p)
        if joined:
            return joined[:MAX_DOC_CHARS_FOR_LLM]
    return doc.text[:MAX_DOC_CHARS_FOR_LLM]


class ProvenanceAnalystAgent(BaseAgent[ProvenanceInput, ProvenanceOutput]):
    agent_id = "A06"
    agent_version = "0.1.0"
    quarantined = True

    async def run(self, inp: ProvenanceInput, ctx: AgentContext) -> AgentOutput[ProvenanceOutput]:
        if not inp.documents:
            return AgentOutput(
                output=ProvenanceOutput(),
                usage=Usage(),
                summary="No documents to analyze for provenance.",
            )

        allow_speaker = not inp.is_speech_claim
        labels_by_doc: dict[UUID, set[str]] = {
            doc.doc_id: _rule_labels(doc, allow_speaker=allow_speaker) for doc in inp.documents
        }
        verified_attributions: list[VerifiedAttribution] = []
        warnings: list[str] = []
        usage = Usage()
        source: Literal["llm+rules", "rules_only"] = "rules_only"

        use_llm = (
            not inp.deterministic_only
            and len(inp.documents) >= 2
            and ctx.router.has_role(ATTRIBUTION_PROMPT)
        )
        if use_llm:
            llm_succeeded = False
            for doc in inp.documents:
                excerpt = _passage_for_llm(doc)
                if not excerpt.strip():
                    continue
                rendered = ctx.prompts.render(
                    ATTRIBUTION_PROMPT,
                    max_attributions=MAX_ATTRIBUTIONS_PER_DOC,
                    passage=excerpt,
                    doc_id=str(doc.doc_id),
                    source=doc.domain or "document",
                )
                try:
                    reply = await ctx.router.complete(
                        rendered.model_role,
                        [Message("system", rendered.system), Message("user", rendered.user)],
                        RawAttributionReply,
                        ctx.governor,
                        max_tokens=700,
                    )
                    usage = usage.plus(reply.usage)
                    llm_succeeded = True
                    if reply.repairs:
                        warnings.append(
                            f"attribution_extract needed {reply.repairs} repair attempt(s)"
                        )
                    for item in reply.value.attributions[:MAX_ATTRIBUTIONS_PER_DOC]:
                        phrase = item.phrase.strip()
                        target = " ".join(item.attributed_to.split())[:200]
                        if not phrase or not target or item.relation == "anonymous":
                            continue
                        span = locate_quote(doc.text, phrase)
                        if span is None:
                            continue
                        start, end = span
                        exact = doc.text[start:end]
                        if not exact or len(exact) > 600:
                            continue
                        verified_attributions.append(
                            VerifiedAttribution(
                                doc_id=doc.doc_id,
                                phrase=exact,
                                attributed_to=target,
                                relation=item.relation,
                                span_start=start,
                                span_end=end,
                            )
                        )
                        if item.relation in ("agency", "document", "named_source"):
                            labels_by_doc[doc.doc_id].add(
                                f"attr:{item.relation}:{_normalize_target(target)}"
                            )
                except RouterError as exc:
                    warnings.append(
                        f"attribution_extract failed ({exc.code.value}); "
                        f"used rules for {doc.doc_id}"
                    )
            if llm_succeeded:
                source = "llm+rules"

        stand_in_nodes: dict[str, UUID] = {}
        source_docs: list[SourceDocument] = []
        for doc in inp.documents:
            cites = {
                stand_in_nodes.setdefault(label, uuid5(NAMESPACE_URL, label))
                for label in labels_by_doc[doc.doc_id]
            }
            source_docs.append(
                SourceDocument(
                    doc_id=doc.doc_id,
                    text=doc.text,
                    published_at=doc.published_at,
                    ownership_group=doc.ownership_group,
                    cites=frozenset(cites),
                    is_primary_record=doc.is_primary_record,
                )
            )
        real_ids = {doc.doc_id for doc in inp.documents}
        all_docs = source_docs + [
            SourceDocument(doc_id=nid, text="") for nid in stand_in_nodes.values()
        ]
        lineage = analyze_lineage(
            all_docs,
            LineagePolicy(
                shingle_size=inp.shingle_size,
                reuse_threshold=inp.reuse_threshold,
                merge_shared_ownership=inp.merge_shared_ownership,
            ),
        )

        groups: list[ProvenanceGroup] = []
        doc_to_group: dict[UUID, UUID] = {}
        circular_ids: list[UUID] = []
        for group in lineage.groups:
            real_members = [uid for uid in group.doc_ids if uid in real_ids]
            if not real_members:
                continue
            for uid in real_members:
                doc_to_group[uid] = group.group_id
            label_counts = Counter(lbl for uid in real_members for lbl in labels_by_doc[uid])
            shared = sorted(lbl for lbl, count in label_counts.items() if count > 1)
            root = group.root_doc_id if group.root_doc_id in real_ids else real_members[0]
            if group.circular_sourcing:
                circular_ids.append(group.group_id)
            groups.append(
                ProvenanceGroup(
                    group_id=group.group_id,
                    doc_ids=real_members,
                    root_doc_id=root,
                    ownership_merged=group.ownership_merged,
                    circular_sourcing=group.circular_sourcing,
                    shared_attributions=shared,
                )
            )

        out = ProvenanceOutput(
            groups=groups,
            doc_to_group=doc_to_group,
            attributions=verified_attributions,
            circular_group_ids=circular_ids,
            attribution_source=source,
        )
        return AgentOutput(
            output=out,
            usage=usage,
            summary=(
                f"Grouped {len(inp.documents)} document(s) into {len(groups)} origin group(s) "
                f"({source})."
            ),
            warnings=warnings,
            output_refs={"origin_group_ids": [g.group_id for g in groups]},
        )
