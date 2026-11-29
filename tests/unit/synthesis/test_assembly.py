"""End-to-end pure tests: documents and labelled evidence in, verdict out.

These scenarios are the executable form of the blueprint's central claims:
  * ten sites repeating one report are ONE origin,
  * circular sourcing never yields strong support,
  * evidence whose quote did not verify never counts.
"""

from datetime import UTC, datetime
from uuid import UUID

from meridian.core import uuid7
from meridian.evidence import SourceDocument
from meridian.schemas import AdversarialOutcome, Directness, Impact, Label, Stance
from meridian.synthesis import EvidenceRecord, assess_claim

WIRE = (
    "Officials in the capital announced on Tuesday that the central bank will raise its "
    "benchmark interest rate by twenty five basis points, citing persistent inflation and a "
    "tight labour market, according to a statement released by the monetary policy committee "
    "after a two day meeting."
)
ECONOMIST_PAPER = (
    "Economists surveyed by a financial newspaper had widely expected a pause, but the "
    "committee voted seven to two in favour of a hike, a decision that surprised currency "
    "traders and pushed the exchange rate sharply higher in afternoon trading."
)
MORTGAGE_PAPER = (
    "Households with variable rate mortgages face higher monthly repayments from next month as "
    "lenders pass on the increase, consumer groups warned, urging borrowers to compare fixed "
    "rate deals before the new rates take effect."
)
OFFICIAL = (
    "The Committee decided to raise the target rate by 25 basis points effective immediately. "
    "Inflation remains above target and the labour market remains tight. The Committee will "
    "continue to monitor incoming data."
)
DENIAL_A = (
    "A spokesperson for the central bank said no decision to change the benchmark rate has been "
    "taken and that reports of an increase are premature and inaccurate, adding that the "
    "committee has not yet met this month."
)
DENIAL_B = (
    "The finance ministry confirmed in a written reply that the policy rate remains unchanged "
    "and that any announcement would come only after the scheduled committee session next week."
)

NOW = datetime(2026, 11, 10, 12, 0, tzinfo=UTC)


def rec(
    text: str,
    *,
    stance: Stance = Stance.SUPPORTS,
    directness: Directness = Directness.DIRECT_SECONDARY,
    reliability: float = 0.9,
    verified: bool = True,
    owner: str | None = None,
    cites: frozenset[UUID] = frozenset(),
    primary_record: bool = False,
    doc_id: UUID | None = None,
) -> EvidenceRecord:
    return EvidenceRecord(
        evidence_id=uuid7(),
        document=SourceDocument(
            doc_id=doc_id or uuid7(),
            text=text,
            published_at=NOW,
            ownership_group=owner,
            cites=cites,
            is_primary_record=primary_record,
        ),
        stance=stance,
        directness=directness,
        reliability=reliability,
        quote_verified=verified,
    )


def wire_copies(n: int) -> list[EvidenceRecord]:
    return [rec(f"Outlet {i} reports: {WIRE} Read more on our site.") for i in range(n)]


def test_ten_sites_repeating_one_report_are_insufficient_not_supported() -> None:
    result = assess_claim(wire_copies(10), coverage=0.9)
    assert result.strength.n_support_groups == 1
    assert len(result.lineage.groups) == 1
    assert result.label is Label.INSUFFICIENT_EVIDENCE
    assert result.rule_id == "R8"


def test_copies_plus_one_independent_report_is_supported() -> None:
    result = assess_claim([*wire_copies(10), rec(ECONOMIST_PAPER)], coverage=0.9)
    assert result.strength.n_support_groups == 2
    assert (result.label, result.rule_id) == (Label.SUPPORTED, "R5")


def test_primary_record_plus_independent_corroboration_is_strong() -> None:
    records = [
        *wire_copies(10),
        rec(ECONOMIST_PAPER),
        rec(OFFICIAL, directness=Directness.PRIMARY, primary_record=True),
    ]
    result = assess_claim(records, coverage=0.9)
    assert result.strength.n_support_groups == 3
    assert result.strength.has_primary_support is True
    assert (result.label, result.rule_id) == (Label.STRONGLY_SUPPORTED, "R4")


def test_high_impact_strong_support_needs_adversarial_check() -> None:
    records = [
        rec(WIRE),
        rec(ECONOMIST_PAPER),
        rec(OFFICIAL, directness=Directness.PRIMARY, primary_record=True),
    ]
    not_run = assess_claim(records, coverage=0.9, impact=Impact.HIGH)
    assert not_run.label is Label.SUPPORTED
    ran = assess_claim(
        records, coverage=0.9, impact=Impact.HIGH, adversarial=AdversarialOutcome.NONE_FOUND
    )
    assert ran.label is Label.STRONGLY_SUPPORTED


def test_circular_sourcing_cannot_reach_strong_support() -> None:
    x_id, y_id = uuid7(), uuid7()
    records = [
        rec(ECONOMIST_PAPER, cites=frozenset({y_id}), doc_id=x_id),
        rec(MORTGAGE_PAPER, cites=frozenset({x_id}), doc_id=y_id),
        rec(WIRE),
        rec(
            OFFICIAL, directness=Directness.PRIMARY
        ),  # primary directness, but not a primary record doc
    ]
    result = assess_claim(records, coverage=0.9)
    assert result.strength.n_support_groups == 3
    assert result.features.circular_sourcing is True
    assert result.label is Label.SUPPORTED


def test_unverified_quotes_are_excluded_and_cannot_support() -> None:
    bad = rec(OFFICIAL, directness=Directness.PRIMARY, verified=False)
    good = rec(ECONOMIST_PAPER)
    result = assess_claim([bad, good], coverage=0.9)
    assert bad.evidence_id in result.excluded_evidence_ids
    assert bad.evidence_id not in result.counted_evidence_ids
    assert result.strength.n_support_groups == 1
    assert result.label is Label.INSUFFICIENT_EVIDENCE


def test_two_independent_denials_contradict_the_claim() -> None:
    records = [
        rec(DENIAL_A, stance=Stance.REFUTES),
        rec(DENIAL_B, stance=Stance.REFUTES),
    ]
    result = assess_claim(records, coverage=0.9)
    assert (result.label, result.rule_id) == (Label.CONTRADICTED, "R3")


def test_credible_evidence_on_both_sides_is_mixed() -> None:
    records = [
        rec(WIRE),
        rec(ECONOMIST_PAPER),
        rec(DENIAL_A, stance=Stance.REFUTES),
        rec(DENIAL_B, stance=Stance.REFUTES),
    ]
    result = assess_claim(records, coverage=0.9)
    assert (result.label, result.rule_id) == (Label.MIXED_EVIDENCE, "R6")


def test_outlets_with_the_same_owner_count_once() -> None:
    records = [
        rec(ECONOMIST_PAPER, owner="MegaMedia"),
        rec(MORTGAGE_PAPER, owner="MegaMedia"),
    ]
    result = assess_claim(records, coverage=0.9)
    assert result.strength.n_support_groups == 1
    assert result.label is Label.INSUFFICIENT_EVIDENCE


def test_several_evidence_rows_from_one_document_count_once() -> None:
    shared_id = uuid7()
    records = [
        rec(OFFICIAL, directness=Directness.PRIMARY, primary_record=True, doc_id=shared_id),
        rec(OFFICIAL, directness=Directness.PRIMARY, primary_record=True, doc_id=shared_id),
    ]
    result = assess_claim(records, coverage=0.9)
    assert len(result.lineage.groups) == 1
    assert result.strength.n_support_groups == 1


def test_low_coverage_overrides_everything() -> None:
    records = [rec(OFFICIAL, directness=Directness.PRIMARY, primary_record=True), rec(WIRE)]
    result = assess_claim(records, coverage=0.3)
    assert (result.label, result.rule_id) == (Label.UNVERIFIED, "R1")


def test_no_evidence_with_good_coverage_is_insufficient() -> None:
    result = assess_claim([], coverage=0.9)
    assert result.label is Label.INSUFFICIENT_EVIDENCE
    assert result.counted_evidence_ids == ()


def test_assessment_is_deterministic() -> None:
    records = [*wire_copies(3), rec(ECONOMIST_PAPER)]
    first = assess_claim(records, coverage=0.9)
    second = assess_claim(list(reversed(records)), coverage=0.9)
    assert (first.label, first.rule_id) == (second.label, second.rule_id)
    assert first.strength == second.strength
