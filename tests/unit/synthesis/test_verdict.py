# ruff: noqa: E501
"""From a research run to a verification result. All evidence below is SYNTHETIC."""

from datetime import UTC, datetime
from uuid import UUID

import pytest

from meridian.core import uuid7
from meridian.schemas import (
    AdversarialOutcome,
    Claim,
    ClaimType,
    ConfidenceMeta,
    Directness,
    Evidence,
    Impact,
    Label,
    SourceType,
    Stance,
    VerificationStatus,
)
from meridian.synthesis import (
    DEFAULT_RELIABILITY,
    ResearchFacts,
    build_verification,
    coverage_from_plan,
    coverage_proxy,
)
from meridian.verification import default_policy

NOW = datetime(2026, 12, 11, 12, 0, tzinfo=UTC)
CLAIM_ID = uuid7()


def claim(impact: Impact = Impact.LOW, needs_context: bool = False) -> Claim:
    return Claim(
        claim_id=CLAIM_ID,
        article_id=uuid7(),
        text="The bank raised its benchmark rate by 25 basis points.",
        original_span=(0, 10),
        claim_type=ClaimType.EVENT,
        check_worthiness=0.9,
        verifiable=True,
        impact=impact,
        needs_context=needs_context,
    )


def ev(
    stance: Stance,
    group: UUID | None,
    *,
    source: SourceType = SourceType.SECONDARY,
    directness: Directness = Directness.DIRECT_SECONDARY,
) -> Evidence:
    return Evidence(
        evidence_id=uuid7(), claim_ids=[CLAIM_ID], source_id=uuid7(), url="https://a.example/x", publisher="a.example",
        retrieved_at=NOW, snapshot_ref="text/aa/bb/x.txt", snapshot_sha256="a" * 64, excerpt="The bank raised rates.",
        excerpt_char_start=0, excerpt_char_end=22, evidence_type=source, directness=directness, stance=stance,
        stance_confidence=ConfidenceMeta(kind="rule_derived", value=None), origin_group_id=group,
        extraction_method="llm_quarantined", verification_status=VerificationStatus.QUOTE_VERIFIED,
    )  # fmt: skip


def facts(
    origins: int = 3, complete: bool = True, circular: frozenset[UUID] = frozenset()
) -> ResearchFacts:
    return ResearchFacts(origins_read=origins, complete=complete, circular_origin_ids=circular)


def verdict(
    evidence: list[Evidence], research: ResearchFacts | None = None, c: Claim | None = None, **kw
):  # type: ignore[no-untyped-def]
    return build_verification(c or claim(), evidence, research or facts(), now=NOW, **kw)


def groups(n: int) -> list[UUID]:
    return [uuid7() for _ in range(n)]


def test_three_independent_refuting_origins_contradict_the_claim() -> None:
    """The live run of 2026-12-11 ('Netanyahu resigned'): three origins refuted it."""
    result = verdict([ev(Stance.REFUTES, g) for g in groups(3)])
    assert result.label is Label.CONTRADICTED and result.rule_id == "R3"
    assert (
        result.strength.n_refute_groups == 3
        and len(result.refuting_evidence_ids) == 3
        and result.key_evidence_ids == []
    )
    assert (
        "contradicted by rule R3" in result.justification
        and "not by a model" in result.justification
    )


def test_two_independent_supporting_origins_support_the_claim() -> None:
    result = verdict([ev(Stance.SUPPORTS, g) for g in groups(2)], facts(2))
    assert (
        result.label is Label.SUPPORTED
        and result.rule_id == "R5"
        and len(result.key_evidence_ids) == 2
    )
    assert "no primary or official source was found" in result.missing_information
    assert "only 2 independent origin(s) were read" in result.missing_information


def test_three_secondary_origins_are_strongly_supported_but_not_for_high_impact_without_a_refutation_check() -> (
    None
):
    support = [ev(Stance.SUPPORTS, g) for g in groups(3)]
    low = verdict(support)
    assert low.label is Label.STRONGLY_SUPPORTED and low.rule_id == "R4"
    high = verdict(support, c=claim(Impact.HIGH))
    assert (
        high.label is Label.SUPPORTED and high.rule_id == "R5"
    )  # R4 needs the adversarial check for HIGH impact
    checked = verdict(support, c=claim(Impact.HIGH), adversarial=AdversarialOutcome.NONE_FOUND)
    assert checked.label is Label.STRONGLY_SUPPORTED


def test_copies_of_one_source_do_not_add_up() -> None:
    (g,) = groups(1)
    result = verdict([ev(Stance.SUPPORTS, g) for _ in range(5)])
    assert (
        result.strength.n_support_groups == 1
        and result.label is Label.INSUFFICIENT_EVIDENCE
        and result.rule_id == "R8"
    )
    assert len(result.key_evidence_ids) == 1  # one key item per origin


def test_one_origin_each_way_is_mixed_evidence() -> None:
    a, b = groups(2)
    result = verdict([ev(Stance.SUPPORTS, a), ev(Stance.REFUTES, b)])
    assert result.label is Label.MIXED_EVIDENCE and result.rule_id == "R6"


def test_reading_a_single_origin_is_not_enough_to_conclude() -> None:
    result = verdict([ev(Stance.REFUTES, groups(1)[0])], facts(1))
    assert (
        result.label is Label.UNVERIFIED
        and result.rule_id == "R1"
        and result.strength.coverage == pytest.approx(1 / 3)
    )


def test_an_interrupted_research_run_cannot_conclude() -> None:
    result = verdict([ev(Stance.REFUTES, g) for g in groups(3)], facts(3, complete=False))
    assert (
        result.label is Label.UNVERIFIED
        and result.rule_id == "R1"
        and result.strength.coverage == 0.5
    )
    assert "the research stopped early (failure or budget)" in result.missing_information


def test_context_only_evidence_is_insufficient_not_supported() -> None:
    result = verdict([ev(Stance.CONTEXT, g) for g in groups(3)])
    assert result.label is Label.INSUFFICIENT_EVIDENCE and result.rule_id == "R8"
    assert "no page directly states or contradicts the claim" in result.missing_information


def test_a_claim_that_needs_context_is_unverified() -> None:
    result = verdict([ev(Stance.SUPPORTS, g) for g in groups(3)], c=claim(needs_context=True))
    assert result.label is Label.UNVERIFIED and result.rule_id == "R1"


def test_one_official_primary_source_is_enough_for_supported() -> None:
    result = verdict(
        [
            ev(
                Stance.SUPPORTS,
                groups(1)[0],
                source=SourceType.PRIMARY_OFFICIAL,
                directness=Directness.PRIMARY,
            )
        ],
        facts(3),
    )
    assert result.label is Label.SUPPORTED and result.rule_id == "R5"
    assert (
        result.strength.has_primary_support
        and "no primary or official source was found" not in result.missing_information
    )


def test_a_primary_refutation_contradicts() -> None:
    result = verdict(
        [
            ev(
                Stance.REFUTES,
                groups(1)[0],
                source=SourceType.PRIMARY_OFFICIAL,
                directness=Directness.PRIMARY,
            )
        ],
        facts(3),
    )
    assert result.label is Label.CONTRADICTED and result.strength.has_primary_refute


def test_circular_sourcing_blocks_strong_support() -> None:
    gs = groups(3)
    plain = verdict([ev(Stance.SUPPORTS, g) for g in gs])
    circular = verdict([ev(Stance.SUPPORTS, g) for g in gs], facts(circular=frozenset({gs[0]})))
    assert plain.label is Label.STRONGLY_SUPPORTED and circular.label is Label.SUPPORTED


def test_reliability_can_be_replaced_and_changes_the_outcome() -> None:
    support = [ev(Stance.SUPPORTS, g) for g in groups(2)]
    assert verdict(support, facts(2)).label is Label.SUPPORTED
    weak = verdict(
        support, facts(2), reliability={**DEFAULT_RELIABILITY, SourceType.SECONDARY: 0.3}
    )  # 0.3 x 0.7 = 0.21 < 0.35: not credible
    assert weak.label is Label.INSUFFICIENT_EVIDENCE and weak.strength.n_support_groups == 0


def test_excluded_evidence_does_not_count() -> None:
    support = [ev(Stance.SUPPORTS, g) for g in groups(3)]
    result = verdict(support, excluded_evidence_ids={support[0].evidence_id})
    assert result.strength.n_support_groups == 2 and result.label is Label.SUPPORTED


def test_evidence_without_an_origin_group_is_refused() -> None:
    with pytest.raises(ValueError, match="no origin group"):
        verdict([ev(Stance.SUPPORTS, None)])


def test_no_evidence_is_insufficient_or_unverified_never_a_guess() -> None:
    assert verdict([], facts(3)).label is Label.INSUFFICIENT_EVIDENCE
    assert verdict([], facts(0)).label is Label.UNVERIFIED


def test_the_same_input_gives_the_same_label_and_numbers() -> None:
    items = [ev(Stance.SUPPORTS, g) for g in groups(2)] + [ev(Stance.REFUTES, groups(1)[0])]
    a, b = verdict(items, facts(3)), verdict(items, facts(3))
    assert (
        a.label,
        a.rule_id,
        a.strength,
        a.key_evidence_ids,
        a.refuting_evidence_ids,
        a.justification,
    ) == (
        b.label,
        b.rule_id,
        b.strength,
        b.key_evidence_ids,
        b.refuting_evidence_ids,
        b.justification,
    )


def test_the_result_carries_the_claim_version_pipeline_and_time() -> None:
    result = verdict(
        [ev(Stance.SUPPORTS, g) for g in groups(2)], facts(2), verification_id=(vid := uuid7())
    )
    assert (
        result.verification_id == vid and result.claim_id == CLAIM_ID and result.claim_version == 1
    )
    assert result.computed_at == NOW and result.pipeline_version.startswith("meridian-")
    assert (
        result.calibrated_probability is None
        and result.adversarial_outcome is AdversarialOutcome.NOT_RUN
    )


@pytest.mark.parametrize(
    ("origins", "complete", "expected"),
    [
        (0, True, 0.0),
        (1, True, 1 / 3),
        (2, True, 2 / 3),
        (3, True, 1.0),
        (9, True, 1.0),
        (3, False, 0.5),
        (1, False, 1 / 3),
        (0, False, 0.0),
    ],
)
def test_coverage_proxy(origins: int, complete: bool, expected: float) -> None:
    assert coverage_proxy(facts(origins, complete)) == pytest.approx(expected)


def test_coverage_proxy_needs_a_positive_target() -> None:
    with pytest.raises(ValueError):
        coverage_proxy(facts(), target=0)


def test_the_default_reliability_table_covers_every_source_type_within_bounds() -> None:
    assert set(DEFAULT_RELIABILITY) == set(SourceType) and all(
        0 < v <= 1 for v in DEFAULT_RELIABILITY.values()
    )
    assert default_policy().min_coverage <= 2 / 3  # two independent origins are enough to leave R1


def test_coverage_from_plan_weights_must_answer_and_diversity() -> None:
    full = coverage_from_plan(
        must_answer_total=2,
        must_answer_answered=2,
        optional_total=1,
        optional_answered=1,
        expected_source_types={SourceType.PRIMARY_OFFICIAL, SourceType.SECONDARY},
        seen_source_types={SourceType.PRIMARY_OFFICIAL, SourceType.SECONDARY},
    )
    assert full == pytest.approx(1.0)
    partial_diversity = coverage_from_plan(
        must_answer_total=2,
        must_answer_answered=2,
        expected_source_types={SourceType.PRIMARY_OFFICIAL, SourceType.SECONDARY},
        seen_source_types={SourceType.SECONDARY},
    )
    assert partial_diversity == pytest.approx(0.75)
    interrupted = coverage_from_plan(must_answer_total=1, must_answer_answered=1, complete=False)
    assert interrupted == pytest.approx(0.5)
    assert coverage_from_plan(must_answer_total=0, must_answer_answered=0) == 0.0


def test_build_verification_uses_plan_coverage_and_caps_incomplete() -> None:
    items = [ev(Stance.SUPPORTS, g) for g in groups(2)]
    planned = build_verification(
        claim(), items, facts(2, complete=True), now=NOW, plan_coverage=0.85
    )
    assert planned.strength.coverage == pytest.approx(0.85)
    assert planned.label is Label.SUPPORTED
    assert "from plan questions" in planned.justification

    interrupted = build_verification(
        claim(), items, facts(2, complete=False), now=NOW, plan_coverage=0.9
    )
    assert interrupted.strength.coverage == pytest.approx(0.5)
    assert interrupted.label is Label.UNVERIFIED

    with pytest.raises(ValueError, match="plan_coverage"):
        build_verification(claim(), items, facts(2), now=NOW, plan_coverage=1.2)
