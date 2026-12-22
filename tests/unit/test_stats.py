"""Statistics: reference values and simulated guarantees (fixed seeds)."""

from __future__ import annotations

import random

import pytest

from ml.stats.monitoring import ErrorRateDetector, detect_increase, normalised_entropy
from ml.stats.rates import (
    RateEstimate,
    benjamini_hochberg,
    calibrated_rate,
    clustered_rate,
    difference_in_differences,
    two_rate_p_value,
    wilson_interval,
)


def _rate(k: int, n: int) -> RateEstimate:
    low, high = wilson_interval(k, n)
    return RateEstimate(k / n, low, high, k, n, n)


def test_wilson_reference_values() -> None:
    assert wilson_interval(8, 10) == pytest.approx((0.4902, 0.9433), abs=1e-4)
    assert wilson_interval(0, 20) == pytest.approx((0.0, 0.1611), abs=1e-4)
    assert wilson_interval(0, 0) == (0.0, 1.0)


def test_clustering_widens_but_never_narrows() -> None:
    identical = clustered_rate([(5, 5), (0, 5), (5, 5), (0, 5)])
    mixed = clustered_rate([(3, 5), (2, 5), (3, 5), (2, 5)])
    assert identical and mixed
    assert identical.rate == mixed.rate == 0.5
    assert identical.half_width > mixed.half_width
    assert mixed.n_effective == 20
    assert clustered_rate([]) is None
    assert clustered_rate([(0, 0)]) is None


def test_clustered_interval_covers_the_truth() -> None:
    rng = random.Random(7)
    covered = 0
    trials = 1000
    for _ in range(trials):
        clusters = []
        for _ in range(15):
            p = rng.betavariate(0.6, 1.4)  # mean 0.3, strongly correlated answers
            clusters.append((sum(rng.random() < p for _ in range(6)), 6))
        est = clustered_rate(clusters)
        assert est
        covered += est.low <= 0.3 <= est.high
    assert covered / trials > 0.90


def test_benjamini_hochberg_example() -> None:
    p = [0.041, 0.001, 0.6, 0.008, 0.039]
    assert benjamini_hochberg(p) == [False, True, False, True, False]
    assert benjamini_hochberg([]) == []


def test_calibration_recovers_the_true_rate() -> None:
    """Detector: finds 80% of errors, 10% false alarms; the true rate is 20%."""
    rng = random.Random(3)
    estimates, covered = [], 0
    for _ in range(300):
        claims = [rng.random() < 0.2 for _ in range(1000)]
        flags = [rng.random() < (0.8 if wrong else 0.1) for wrong in claims]
        flagged = [w for w, f in zip(claims, flags, strict=True) if f]
        unflagged = [w for w, f in zip(claims, flags, strict=True) if not f]
        result = calibrated_rate(
            _rate(sum(flags), 1000),
            flagged_correct=sum(rng.sample(flagged, 60)),
            flagged_labels=60,
            unflagged_wrong=sum(rng.sample(unflagged, 60)),
            unflagged_labels=60,
        )
        assert result
        estimates.append(result.rate)
        covered += result.low <= 0.2 <= result.high
    assert sum(estimates) / 300 == pytest.approx(0.2, abs=0.01)
    assert covered / 300 > 0.90


def test_calibration_needs_labels_in_both_groups() -> None:
    assert (
        calibrated_rate(
            _rate(10, 100),
            flagged_correct=5,
            flagged_labels=50,
            unflagged_wrong=0,
            unflagged_labels=19,
        )
        is None
    )


def test_difference_in_differences_removes_model_wide_change() -> None:
    same_shift = difference_in_differences(
        _rate(60, 100), _rate(30, 100), _rate(60, 100), _rate(30, 100)
    )
    assert same_shift.effect == 0
    assert same_shift.verdict == "no_measurable_effect"
    real = difference_in_differences(_rate(60, 100), _rate(10, 100), _rate(5, 100), _rate(5, 100))
    assert real.verdict == "improved"
    worse = difference_in_differences(_rate(10, 100), _rate(60, 100), _rate(5, 100), _rate(5, 100))
    assert worse.verdict == "worsened"


def test_two_rate_p_value() -> None:
    assert two_rate_p_value(_rate(50, 100), _rate(50, 100)) == pytest.approx(1.0)
    assert two_rate_p_value(_rate(70, 100), _rate(40, 100)) < 0.001
    assert two_rate_p_value(_rate(0, 100), _rate(0, 100)) == 1.0


def test_detector_false_alarm_guarantee() -> None:
    """Average scans until a false alarm must be at least the configured 50."""
    rng = random.Random(11)
    lengths = []
    for _ in range(300):
        detector = ErrorRateDetector(0.2, min_scans_between_false_alarms=50)
        scans = 1
        while not detector.update(sum(rng.random() < 0.2 for _ in range(20)) / 20) and scans < 2000:
            scans += 1
        lengths.append(scans)
    assert sum(lengths) / len(lengths) >= 50


def test_detector_catches_a_large_increase_quickly() -> None:
    assert not detect_increase([0.2] * 30, 0.25)
    history = [0.2] * 10
    for _ in range(8):
        history.append(0.7)
        if detect_increase(history, 0.25):
            return
    pytest.fail("increase not detected within 8 scans")


def test_entropy_bounds() -> None:
    assert normalised_entropy([5]) == 0
    assert normalised_entropy([1, 1, 1, 1]) == pytest.approx(1)
    assert 0 < normalised_entropy([3, 1]) < 1
