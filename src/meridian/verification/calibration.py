"""Pure confidence calibration and calibration metrics (blueprint 5.7)."""

from __future__ import annotations

import math
from collections.abc import Sequence
from dataclasses import dataclass

from meridian.schemas import EvidenceStrength, MeridianModel, VerificationResult


class PlattCalibrator(MeridianModel):
    """Logistic calibrator over EvidenceStrength features."""

    version: str
    weights: tuple[float, float, float, float, float, float, float]
    bias: float


@dataclass(frozen=True, slots=True)
class CalibrationSample:
    strength: EvidenceStrength
    label_correct: bool


def strength_features(
    strength: EvidenceStrength,
) -> tuple[float, float, float, float, float, float, float]:
    return (
        strength.support_mass,
        strength.refute_mass,
        strength.coverage,
        min(strength.n_support_groups, 5) / 5.0,
        min(strength.n_refute_groups, 5) / 5.0,
        1.0 if strength.has_primary_support else 0.0,
        1.0 if strength.has_primary_refute else 0.0,
    )


def _sigmoid(z: float) -> float:
    if z >= 0:
        return 1.0 / (1.0 + math.exp(-z))
    exp_z = math.exp(z)
    return exp_z / (1.0 + exp_z)


def fit_platt_calibrator(
    samples: Sequence[CalibrationSample],
    *,
    version: str = "platt-v1",
    epochs: int = 300,
    learning_rate: float = 0.25,
    l2: float = 0.01,
) -> PlattCalibrator:
    """Fit a deterministic logistic calibrator on labelled verification samples."""
    if len(samples) < 4:
        raise ValueError("at least 4 calibration samples are required")
    if epochs < 1:
        raise ValueError("epochs must be >= 1")
    weights = [0.0] * 7
    bias = 0.0
    n = float(len(samples))

    for _ in range(epochs):
        grad_w = [0.0] * 7
        grad_b = 0.0
        for sample in samples:
            x = strength_features(sample.strength)
            y = 1.0 if sample.label_correct else 0.0
            pred = _sigmoid(sum(w * xi for w, xi in zip(weights, x, strict=True)) + bias)
            err = pred - y
            for idx, xi in enumerate(x):
                grad_w[idx] += err * xi
            grad_b += err
        for idx in range(7):
            weights[idx] -= learning_rate * (grad_w[idx] / n + l2 * weights[idx])
        bias -= learning_rate * (grad_b / n)

    return PlattCalibrator(
        version=version,
        weights=(
            weights[0],
            weights[1],
            weights[2],
            weights[3],
            weights[4],
            weights[5],
            weights[6],
        ),
        bias=bias,
    )


def predict_probability(calibrator: PlattCalibrator, strength: EvidenceStrength) -> float:
    """Return calibrated probability in (0, 1)."""
    x = strength_features(strength)
    z = sum(w * xi for w, xi in zip(calibrator.weights, x, strict=True)) + calibrator.bias
    return max(0.0, min(1.0, _sigmoid(z)))


def apply_calibration(
    result: VerificationResult, calibrator: PlattCalibrator | None
) -> VerificationResult:
    """Attach calibrated probability when a trained calibrator is supplied; else keep None."""
    if calibrator is None:
        return result
    prob = predict_probability(calibrator, result.strength)
    return result.model_copy(
        update={"calibrated_probability": prob, "calibration_version": calibrator.version}
    )


def brier_score(probabilities: Sequence[float], outcomes: Sequence[bool]) -> float:
    """Mean squared error between predicted probabilities and boolean outcomes."""
    if not probabilities or len(probabilities) != len(outcomes):
        raise ValueError("probabilities and outcomes must be non-empty and equal length")
    total = sum(
        (p - (1.0 if y else 0.0)) ** 2 for p, y in zip(probabilities, outcomes, strict=True)
    )
    return total / len(probabilities)


def expected_calibration_error(
    probabilities: Sequence[float],
    outcomes: Sequence[bool],
    *,
    n_bins: int = 15,
) -> float:
    """Equal-mass Expected Calibration Error (ECE) per blueprint section 5.7."""
    if not probabilities or len(probabilities) != len(outcomes):
        raise ValueError("probabilities and outcomes must be non-empty and equal length")
    if n_bins < 1:
        raise ValueError("n_bins must be >= 1")
    pairs = sorted(zip(probabilities, outcomes, strict=True), key=lambda pair: pair[0])
    total = len(pairs)
    bins = min(n_bins, total)
    ece = 0.0
    for i in range(bins):
        start = (i * total) // bins
        end = ((i + 1) * total) // bins
        chunk = pairs[start:end]
        if not chunk:
            continue
        avg_conf = sum(p for p, _ in chunk) / len(chunk)
        avg_acc = sum(1.0 for _, y in chunk if y) / len(chunk)
        ece += (len(chunk) / total) * abs(avg_acc - avg_conf)
    return ece
