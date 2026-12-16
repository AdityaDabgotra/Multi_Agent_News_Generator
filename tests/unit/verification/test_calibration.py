"""Unit tests for pure confidence calibration and ECE/Brier metrics. SYNTHETIC data."""

from __future__ import annotations

from datetime import UTC, datetime

import pytest

from meridian.core import uuid7
from meridian.schemas import AdversarialOutcome, EvidenceStrength, Label, VerificationResult
from meridian.verification import (
    CalibrationSample,
    apply_calibration,
    brier_score,
    expected_calibration_error,
    fit_platt_calibrator,
    predict_probability,
)


def _strength(
    support: float, coverage: float, groups: int, primary: bool = False
) -> EvidenceStrength:
    return EvidenceStrength(
        support_mass=support,
        refute_mass=0.0,
        coverage=coverage,
        n_support_groups=groups,
        n_refute_groups=0,
        has_primary_support=primary,
        has_primary_refute=False,
    )


def test_platt_calibrator_separates_strong_from_weak_evidence() -> None:
    samples = [
        CalibrationSample(_strength(0.9, 1.0, 3, primary=True), True),
        CalibrationSample(_strength(0.85, 0.9, 2, primary=True), True),
        CalibrationSample(_strength(0.8, 0.85, 2), True),
        CalibrationSample(_strength(0.1, 0.2, 0), False),
        CalibrationSample(_strength(0.2, 0.3, 0), False),
        CalibrationSample(_strength(0.15, 0.4, 0), False),
    ]
    cal = fit_platt_calibrator(samples, version="platt-test-v1", epochs=400)
    high_p = predict_probability(cal, _strength(0.9, 1.0, 3, primary=True))
    low_p = predict_probability(cal, _strength(0.1, 0.2, 0))
    assert 0.5 < high_p <= 1.0
    assert 0.0 <= low_p < 0.5
    assert high_p > low_p


def test_apply_calibration_requires_calibrator_and_ece_brier_bounds() -> None:
    now = datetime(2026, 12, 16, tzinfo=UTC)
    s = _strength(0.8, 0.9, 2)
    base = VerificationResult(
        verification_id=uuid7(),
        claim_id=uuid7(),
        label=Label.SUPPORTED,
        rule_id="R5",
        strength=s,
        calibrated_probability=None,
        calibration_version=None,
        key_evidence_ids=[],
        refuting_evidence_ids=[],
        missing_information=[],
        adversarial_queries=[],
        adversarial_outcome=AdversarialOutcome.NONE_FOUND,
        justification="Supported.",
        computed_at=now,
        claim_version=1,
        pipeline_version="meridian-0.1",
    )
    assert apply_calibration(base, None).calibrated_probability is None

    samples = [
        CalibrationSample(_strength(0.9, 1.0, 3, True), True),
        CalibrationSample(_strength(0.8, 0.9, 2), True),
        CalibrationSample(_strength(0.2, 0.3, 0), False),
        CalibrationSample(_strength(0.1, 0.2, 0), False),
    ]
    cal = fit_platt_calibrator(samples, version="platt-v1")
    calibrated = apply_calibration(base, cal)
    assert calibrated.calibrated_probability is not None
    assert calibrated.calibration_version == "platt-v1"

    assert brier_score([1.0, 0.0], [True, False]) == pytest.approx(0.0)
    assert expected_calibration_error([0.9, 0.1], [True, False], n_bins=2) == pytest.approx(0.1)
