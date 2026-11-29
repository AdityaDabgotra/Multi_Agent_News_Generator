"""Source lineage and independence analysis (blueprint 5.5, agent A06 algorithmic part).

Goal: map every evidence document to an *origin group* (a report lineage). Corroboration counts
origin groups, never URLs: ten outlets repeating one wire story are ONE origin.

Signals used (all deterministic, standard library only):
  * explicit citation / link from one document to another document in the set,
  * text reuse, measured as word-shingle *containment* (|A & B| / min(|A|, |B|)),
  * shared ownership (optional): outlets with the same owner are merged for corroboration.
Unknown relationships with high overlap default to DEPENDENT (the conservative choice, because
falsely counting dependence is cheaper than falsely counting independence).

Known limitations (documented, not hidden): translations and heavy paraphrase are not detected
by text reuse; two outlets that independently quote the same official statement may be grouped
together when the overlap is high. Complexity is O(n^2) in the number of documents, which is fine
for the tens of documents per claim this is designed for.
"""

from __future__ import annotations

import re
from collections import defaultdict
from collections.abc import Iterable, Sequence
from dataclasses import dataclass, field
from datetime import datetime
from typing import Literal
from uuid import UUID, uuid5

_NAMESPACE = UUID("6f1c2d3e-4b5a-4c7d-8e9f-0a1b2c3d4e5f")
_TOKEN = re.compile(r"\w+", re.UNICODE)


@dataclass(frozen=True, slots=True)
class SourceDocument:
    """Minimal, pure-logic view of a retrieved document."""

    doc_id: UUID
    text: str
    published_at: datetime | None = None
    ownership_group: str | None = None
    cites: frozenset[UUID] = frozenset()  # ids of other documents this one explicitly cites/links
    is_primary_record: bool = False  # the document IS the original record (statement, filing, data)

    def __post_init__(self) -> None:
        if self.published_at is not None and self.published_at.tzinfo is None:
            raise ValueError("published_at must be timezone-aware")


@dataclass(frozen=True, slots=True)
class LineagePolicy:
    shingle_size: int = 5
    min_tokens: int = 8  # shorter documents are only compared by exact normalized equality
    reuse_threshold: float = 0.4  # containment at or above this creates a reuse edge
    citation_confidence: float = 0.95
    merge_shared_ownership: bool = True

    def __post_init__(self) -> None:
        if self.shingle_size < 1 or self.min_tokens < 1:
            raise ValueError("shingle_size and min_tokens must be >= 1")
        if not 0.0 < self.reuse_threshold <= 1.0:
            raise ValueError("reuse_threshold must be in (0, 1]")


EdgeRelation = Literal["citation", "text_reuse", "ownership"]


@dataclass(frozen=True, slots=True)
class DerivationEdge:
    derived_doc: UUID  # the later / citing document
    origin_doc: UUID  # the earlier / cited document
    relation: EdgeRelation
    confidence: float
    directed: bool = True  # False when direction could not be established from timestamps


@dataclass(frozen=True, slots=True)
class OriginGroup:
    group_id: UUID
    doc_ids: tuple[UUID, ...]
    root_doc_id: UUID
    ownership_merged: bool
    circular_sourcing: bool


@dataclass(frozen=True, slots=True)
class LineageResult:
    groups: tuple[OriginGroup, ...]
    edges: tuple[DerivationEdge, ...]
    doc_to_group: dict[UUID, UUID] = field(default_factory=dict)

    def group_of(self, doc_id: UUID) -> UUID:
        return self.doc_to_group[doc_id]

    @property
    def circular_group_ids(self) -> frozenset[UUID]:
        return frozenset(g.group_id for g in self.groups if g.circular_sourcing)


def normalize_tokens(text: str) -> list[str]:
    """Lowercase word tokens (punctuation and case ignored)."""
    return _TOKEN.findall(text.lower())


def shingles(tokens: Sequence[str], size: int) -> frozenset[str]:
    if len(tokens) < size:
        return frozenset({" ".join(tokens)}) if tokens else frozenset()
    return frozenset(" ".join(tokens[i : i + size]) for i in range(len(tokens) - size + 1))


def containment(a: frozenset[str], b: frozenset[str]) -> float:
    """|A & B| / min(|A|, |B|). 1.0 means the smaller document is fully contained in the other."""
    if not a or not b:
        return 0.0
    return len(a & b) / min(len(a), len(b))


class _UnionFind:
    def __init__(self, items: Iterable[UUID]) -> None:
        self._parent = {item: item for item in items}

    def find(self, item: UUID) -> UUID:
        while self._parent[item] != item:
            self._parent[item] = self._parent[self._parent[item]]
            item = self._parent[item]
        return item

    def union(self, a: UUID, b: UUID) -> None:
        root_a, root_b = self.find(a), self.find(b)
        if root_a != root_b:
            # deterministic: the smaller UUID becomes the representative
            keep, drop = (root_a, root_b) if root_a < root_b else (root_b, root_a)
            self._parent[drop] = keep


def _order(a: SourceDocument, b: SourceDocument) -> tuple[SourceDocument, SourceDocument, bool]:
    """Return (derived, origin, directed) for two documents with overlapping text."""
    if (
        a.published_at is not None
        and b.published_at is not None
        and a.published_at != b.published_at
    ):
        if a.published_at > b.published_at:
            return a, b, True
        return b, a, True
    # Direction unknown: deterministic tie-break, flagged as undirected.
    if a.doc_id > b.doc_id:
        return a, b, False
    return b, a, False


def _has_cycle(nodes: set[UUID], edges: list[tuple[UUID, UUID]]) -> bool:
    """Kahn's algorithm: True if the directed graph restricted to ``nodes`` contains a cycle."""
    indegree = {n: 0 for n in nodes}
    outgoing: dict[UUID, list[UUID]] = defaultdict(list)
    for src, dst in edges:
        if src in nodes and dst in nodes and src != dst:
            outgoing[src].append(dst)
            indegree[dst] += 1
    queue = [n for n, d in indegree.items() if d == 0]
    seen = 0
    while queue:
        node = queue.pop()
        seen += 1
        for nxt in outgoing[node]:
            indegree[nxt] -= 1
            if indegree[nxt] == 0:
                queue.append(nxt)
    return seen != len(nodes)


def analyze_lineage(
    documents: Sequence[SourceDocument], policy: LineagePolicy | None = None
) -> LineageResult:
    """Compute origin groups, derivation edges and circular-sourcing flags for a document set."""
    policy = policy or LineagePolicy()
    ids = [d.doc_id for d in documents]
    if len(set(ids)) != len(ids):
        raise ValueError("duplicate doc_id in documents")
    by_id = {d.doc_id: d for d in documents}

    edges: list[DerivationEdge] = []
    uf = _UnionFind(ids)
    ownership_pairs: set[frozenset[UUID]] = set()

    # 1. explicit citations (directed, high confidence). Unknown targets are external and ignored.
    cite_edges: list[tuple[UUID, UUID]] = []
    for doc in documents:
        for target in sorted(doc.cites):
            if target in by_id and target != doc.doc_id:
                edges.append(
                    DerivationEdge(doc.doc_id, target, "citation", policy.citation_confidence)
                )
                cite_edges.append((doc.doc_id, target))
                uf.union(doc.doc_id, target)

    # 2. text reuse (pairwise containment of word shingles).
    tokens = {d.doc_id: normalize_tokens(d.text) for d in documents}
    sh = {i: shingles(t, policy.shingle_size) for i, t in tokens.items()}
    ordered = sorted(documents, key=lambda d: d.doc_id)
    for i, a in enumerate(ordered):
        for b in ordered[i + 1 :]:
            ta, tb = tokens[a.doc_id], tokens[b.doc_id]
            if len(ta) < policy.min_tokens or len(tb) < policy.min_tokens:
                score = 1.0 if ta and ta == tb else 0.0  # too short to judge: exact equality only
            else:
                score = containment(sh[a.doc_id], sh[b.doc_id])
            if score >= policy.reuse_threshold:
                derived, origin, directed = _order(a, b)
                edges.append(
                    DerivationEdge(derived.doc_id, origin.doc_id, "text_reuse", score, directed)
                )
                uf.union(a.doc_id, b.doc_id)

    # 3. shared ownership (merges outlets that are not editorially independent).
    if policy.merge_shared_ownership:
        owners: dict[str, list[SourceDocument]] = defaultdict(list)
        for doc in ordered:
            if doc.ownership_group:
                owners[doc.ownership_group].append(doc)
        for members in owners.values():
            for first, other in zip(members, members[1:], strict=False):
                derived, origin, directed = _order(first, other)
                edges.append(
                    DerivationEdge(derived.doc_id, origin.doc_id, "ownership", 1.0, directed)
                )
                ownership_pairs.add(frozenset({first.doc_id, other.doc_id}))
                uf.union(first.doc_id, other.doc_id)

    # 4. build groups
    members_by_root: dict[UUID, list[UUID]] = defaultdict(list)
    for doc_id in ids:
        members_by_root[uf.find(doc_id)].append(doc_id)

    groups: list[OriginGroup] = []
    doc_to_group: dict[UUID, UUID] = {}
    for member_ids in members_by_root.values():
        member_set = set(member_ids)
        member_docs = sorted((by_id[i] for i in member_ids), key=lambda d: d.doc_id)
        primaries = [d for d in member_docs if d.is_primary_record]
        dated = [(d.published_at, d.doc_id) for d in member_docs if d.published_at is not None]
        if primaries:
            root_id = primaries[0].doc_id
        elif dated:
            root_id = min(dated)[1]
        else:
            root_id = member_docs[0].doc_id
        merged = any(pair <= member_set for pair in ownership_pairs)
        circular = (not primaries) and _has_cycle(member_set, cite_edges)
        group_id = uuid5(_NAMESPACE, ",".join(sorted(str(i) for i in member_ids)))
        groups.append(
            OriginGroup(
                group_id=group_id,
                doc_ids=tuple(sorted(member_ids)),
                root_doc_id=root_id,
                ownership_merged=merged,
                circular_sourcing=circular,
            )
        )
        for doc_id in member_ids:
            doc_to_group[doc_id] = group_id

    groups.sort(key=lambda g: g.doc_ids)
    return LineageResult(tuple(groups), tuple(edges), doc_to_group)
