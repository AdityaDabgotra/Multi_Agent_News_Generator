from datetime import UTC, datetime, timedelta
from uuid import UUID

import pytest
from hypothesis import given, settings
from hypothesis import strategies as st

from meridian.core import uuid7
from meridian.evidence import (
    LineagePolicy,
    SourceDocument,
    analyze_lineage,
    containment,
    normalize_tokens,
    shingles,
)

T0 = datetime(2026, 11, 10, 9, 0, tzinfo=UTC)

WIRE = (
    "Officials in the capital announced on Tuesday that the central bank will raise its "
    "benchmark interest rate by twenty five basis points, citing persistent inflation and a "
    "tight labour market, according to a statement released by the monetary policy committee "
    "after a two day meeting."
)
INDEPENDENT_A = (
    "Economists surveyed by a financial newspaper had widely expected a pause, but the "
    "committee voted seven to two in favour of a hike, a decision that surprised currency "
    "traders and pushed the exchange rate sharply higher in afternoon trading."
)
INDEPENDENT_B = (
    "Households with variable rate mortgages face higher monthly repayments from next month as "
    "lenders pass on the increase, consumer groups warned, urging borrowers to compare fixed "
    "rate deals before the new rates take effect."
)
PRIMARY = (
    "The Committee decided to raise the target rate by 25 basis points effective immediately. "
    "Inflation remains above target and the labour market remains tight. The Committee will "
    "continue to monitor incoming data."
)


def doc(
    text: str,
    *,
    minutes: int | None = None,
    owner: str | None = None,
    cites: frozenset[UUID] = frozenset(),
    primary: bool = False,
    doc_id: UUID | None = None,
) -> SourceDocument:
    return SourceDocument(
        doc_id=doc_id or uuid7(),
        text=text,
        published_at=None if minutes is None else T0 + timedelta(minutes=minutes),
        ownership_group=owner,
        cites=cites,
        is_primary_record=primary,
    )


def wire_copy(i: int, minutes: int | None = None) -> SourceDocument:
    return doc(f"Outlet {i} reports: {WIRE} Read more on our site.", minutes=minutes)


def test_helpers_tokenize_ignoring_case_and_punctuation() -> None:
    assert normalize_tokens("Hello, WORLD! It's 5-6.") == ["hello", "world", "it", "s", "5", "6"]
    assert shingles(["a", "b"], 5) == frozenset({"a b"})
    assert shingles([], 5) == frozenset()
    a, b = frozenset({"x", "y"}), frozenset({"x", "y", "z", "w"})
    assert containment(a, b) == 1.0
    assert containment(a, frozenset()) == 0.0


def test_ten_wire_copies_form_one_group() -> None:
    docs = [wire_copy(i) for i in range(10)]
    result = analyze_lineage(docs)
    assert len(result.groups) == 1
    assert len(result.groups[0].doc_ids) == 10
    assert not result.groups[0].circular_sourcing


def test_independent_reports_stay_separate() -> None:
    result = analyze_lineage([doc(WIRE), doc(INDEPENDENT_A), doc(INDEPENDENT_B), doc(PRIMARY)])
    assert len(result.groups) == 4


def test_wire_copies_plus_independent_reports() -> None:
    docs = [wire_copy(i) for i in range(5)] + [doc(INDEPENDENT_A), doc(PRIMARY)]
    result = analyze_lineage(docs)
    assert len(result.groups) == 3
    assert sorted(len(g.doc_ids) for g in result.groups) == [1, 1, 5]


def test_explicit_citation_links_documents_without_text_overlap() -> None:
    origin = doc(PRIMARY, primary=True)
    follower = doc(INDEPENDENT_A, cites=frozenset({origin.doc_id}))
    result = analyze_lineage([origin, follower])
    assert len(result.groups) == 1
    assert result.groups[0].root_doc_id == origin.doc_id
    assert any(e.relation == "citation" for e in result.edges)


def test_citation_to_document_outside_the_set_is_ignored() -> None:
    d = doc(INDEPENDENT_A, cites=frozenset({uuid7()}))
    result = analyze_lineage([d, doc(INDEPENDENT_B)])
    assert len(result.groups) == 2
    assert result.edges == ()


def test_self_citation_is_ignored() -> None:
    d = doc(INDEPENDENT_A, doc_id=uuid7())
    d = SourceDocument(d.doc_id, d.text, d.published_at, None, frozenset({d.doc_id}))
    result = analyze_lineage([d])
    assert len(result.groups) == 1 and not result.groups[0].circular_sourcing


def test_reuse_edge_direction_follows_timestamps() -> None:
    first = doc(WIRE, minutes=0)
    later = doc(f"{WIRE} Extra sentence added by a local outlet.", minutes=30)
    result = analyze_lineage([later, first])
    edge = next(e for e in result.edges if e.relation == "text_reuse")
    assert edge.origin_doc == first.doc_id and edge.derived_doc == later.doc_id
    assert edge.directed is True
    assert result.groups[0].root_doc_id == first.doc_id


def test_reuse_edge_is_undirected_without_timestamps() -> None:
    result = analyze_lineage([doc(WIRE), doc(WIRE + " Added.")])
    edge = next(e for e in result.edges if e.relation == "text_reuse")
    assert edge.directed is False


def test_shared_ownership_merges_independent_texts() -> None:
    a = doc(INDEPENDENT_A, owner="MegaMedia")
    b = doc(INDEPENDENT_B, owner="MegaMedia")
    result = analyze_lineage([a, b, doc(PRIMARY)])
    assert len(result.groups) == 2
    merged = next(g for g in result.groups if len(g.doc_ids) == 2)
    assert merged.ownership_merged is True


def test_ownership_merge_can_be_disabled() -> None:
    a = doc(INDEPENDENT_A, owner="MegaMedia")
    b = doc(INDEPENDENT_B, owner="MegaMedia")
    result = analyze_lineage([a, b], LineagePolicy(merge_shared_ownership=False))
    assert len(result.groups) == 2


def test_mutual_citation_without_primary_is_circular() -> None:
    a_id, b_id = uuid7(), uuid7()
    a = doc(INDEPENDENT_A, cites=frozenset({b_id}), doc_id=a_id)
    b = doc(INDEPENDENT_B, cites=frozenset({a_id}), doc_id=b_id)
    result = analyze_lineage([a, b])
    assert len(result.groups) == 1
    assert result.groups[0].circular_sourcing is True
    assert result.circular_group_ids == {result.groups[0].group_id}


def test_three_cycle_is_circular() -> None:
    ids = [uuid7(), uuid7(), uuid7()]
    texts = [INDEPENDENT_A, INDEPENDENT_B, PRIMARY]
    docs = [doc(texts[i], cites=frozenset({ids[(i + 1) % 3]}), doc_id=ids[i]) for i in range(3)]
    assert analyze_lineage(docs).groups[0].circular_sourcing is True


def test_cycle_with_primary_record_is_not_circular() -> None:
    a_id, b_id = uuid7(), uuid7()
    a = doc(PRIMARY, cites=frozenset({b_id}), doc_id=a_id, primary=True)
    b = doc(INDEPENDENT_B, cites=frozenset({a_id}), doc_id=b_id)
    assert analyze_lineage([a, b]).groups[0].circular_sourcing is False


def test_one_way_citation_chain_is_not_circular() -> None:
    a = doc(PRIMARY)
    b = doc(INDEPENDENT_A, cites=frozenset({a.doc_id}))
    c = doc(INDEPENDENT_B, cites=frozenset({b.doc_id}))
    result = analyze_lineage([a, b, c])
    assert len(result.groups) == 1 and not result.groups[0].circular_sourcing


def test_short_texts_only_match_when_identical() -> None:
    same = analyze_lineage([doc("Rates rise today."), doc("rates rise today")])
    assert len(same.groups) == 1
    different = analyze_lineage([doc("Rates rise today."), doc("Rates fall today.")])
    assert len(different.groups) == 2


def test_duplicate_doc_ids_rejected() -> None:
    d = doc(WIRE)
    with pytest.raises(ValueError):
        analyze_lineage([d, d])


def test_naive_published_at_rejected() -> None:
    with pytest.raises(ValueError):
        SourceDocument(uuid7(), WIRE, published_at=datetime(2026, 1, 1))


def test_invalid_policy_rejected() -> None:
    with pytest.raises(ValueError):
        LineagePolicy(reuse_threshold=0.0)
    with pytest.raises(ValueError):
        LineagePolicy(shingle_size=0)


def test_empty_input_gives_empty_result() -> None:
    result = analyze_lineage([])
    assert result.groups == () and result.edges == () and result.doc_to_group == {}


def test_group_ids_are_deterministic_and_order_independent() -> None:
    docs = [wire_copy(i) for i in range(4)] + [doc(INDEPENDENT_A)]
    forward = analyze_lineage(docs)
    backward = analyze_lineage(list(reversed(docs)))
    assert {g.group_id for g in forward.groups} == {g.group_id for g in backward.groups}


def test_primary_record_is_chosen_as_root_over_earlier_timestamp() -> None:
    early_copy = doc(WIRE, minutes=0)
    official = doc(WIRE + " Official release.", minutes=60, primary=True)
    result = analyze_lineage([early_copy, official])
    assert result.groups[0].root_doc_id == official.doc_id


@settings(max_examples=60, deadline=None)
@given(st.lists(st.sampled_from([WIRE, INDEPENDENT_A, INDEPENDENT_B, PRIMARY]), max_size=8))
def test_groups_partition_the_documents(texts: list[str]) -> None:
    docs = [doc(t) for t in texts]
    result = analyze_lineage(docs)
    all_ids = [i for g in result.groups for i in g.doc_ids]
    assert sorted(all_ids) == sorted(d.doc_id for d in docs)
    for g in result.groups:
        for doc_id in g.doc_ids:
            assert result.group_of(doc_id) == g.group_id
    # identical texts always share a group
    by_text: dict[str, set[UUID]] = {}
    for d in docs:
        by_text.setdefault(d.text, set()).add(result.group_of(d.doc_id))
    assert all(len(groups) == 1 for groups in by_text.values())
