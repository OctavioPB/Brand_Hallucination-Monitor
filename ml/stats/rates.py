"""Rates, intervals and corrections for repeated LLM sampling.

Pure functions, standard library only. Conventions used throughout:

- An *observation* is one sampled AI answer; a *cluster* is one prompt. Answers to
  the same prompt are correlated, so every interval is widened by the design effect.
- All intervals are two-sided and default to 95%.
"""
from __future__ import annotations

import math
from collections.abc import Sequence
from dataclasses import asdict, dataclass
from statistics import NormalDist

_NORMAL = NormalDist()


def _z(confidence: float) -> float:
    return _NORMAL.inv_cdf(0.5 + confidence / 2)


@dataclass(frozen=True)
class RateEstimate:
    """A proportion with its uncertainty."""

    rate: float
    low: float
    high: float
    events: int
    n: int
    n_effective: float

    @property
    def half_width(self) -> float:
        return (self.high - self.low) / 2

    def to_dict(self) -> dict[str, float]:
        return {k: round(v, 4) for k, v in asdict(self).items()}


def wilson_interval(events: float, n: float, confidence: float = 0.95) -> tuple[float, float]:
    """Wilson score interval. Accepts a non-integer (effective) sample size."""
    if n <= 0:
        return 0.0, 1.0
    z = _z(confidence)
    p = events / n
    denom = 1 + z * z / n
    centre = (p + z * z / (2 * n)) / denom
    half = z * math.sqrt(p * (1 - p) / n + z * z / (4 * n * n)) / denom
    return max(0.0, centre - half), min(1.0, centre + half)


def clustered_rate(
    clusters: Sequence[tuple[int, int]], confidence: float = 0.95
) -> RateEstimate | None:
    """Pooled rate over ``(events, answers)`` clusters, one cluster per prompt.

    Uses the cluster-robust variance of the pooled rate to derive a design effect, then
    a Wilson interval on the effective sample size. The design effect is floored at 1,
    so clustering can widen an interval but never narrow it. When every answer agrees
    (rate 0 or 1) the design effect cannot be estimated and the interval is optimistic.
    """
    clusters = [(k, n) for k, n in clusters if n > 0]
    if not clusters:
        return None
    events = sum(k for k, _ in clusters)
    n = sum(m for _, m in clusters)
    p = events / n
    g = len(clusters)

    deff = 1.0
    if g > 1 and 0 < p < 1:
        robust = g / (g - 1) * sum((k - p * m) ** 2 for k, m in clusters) / n**2
        deff = max(1.0, robust / (p * (1 - p) / n))
    n_eff = n / deff
    low, high = wilson_interval(p * n_eff, n_eff, confidence)
    return RateEstimate(p, low, high, events, n, n_eff)


def two_rate_p_value(a: RateEstimate, b: RateEstimate) -> float:
    """Two-sided pooled z-test on effective sample sizes."""
    pooled = (a.rate * a.n_effective + b.rate * b.n_effective) / (a.n_effective + b.n_effective)
    var = pooled * (1 - pooled) * (1 / a.n_effective + 1 / b.n_effective)
    if var <= 0:
        return 1.0
    return 2 * (1 - _NORMAL.cdf(abs(a.rate - b.rate) / math.sqrt(var)))


def benjamini_hochberg(p_values: Sequence[float], q: float = 0.05) -> list[bool]:
    """Return which hypotheses are rejected at false discovery rate ``q``."""
    m = len(p_values)
    order = sorted(range(m), key=lambda i: p_values[i])
    cutoff = 0
    for rank, i in enumerate(order, start=1):
        if p_values[i] <= q * rank / m:
            cutoff = rank
    rejected = [False] * m
    for i in order[:cutoff]:
        rejected[i] = True
    return rejected


@dataclass(frozen=True)
class CalibratedRate:
    rate: float
    low: float
    high: float
    precision: float
    miss_rate: float
    flagged_labels: int
    unflagged_labels: int

    def to_dict(self) -> dict[str, float]:
        return {k: round(v, 4) for k, v in asdict(self).items()}


def calibrated_rate(
    raw: RateEstimate,
    *,
    flagged_correct: int,
    flagged_labels: int,
    unflagged_wrong: int,
    unflagged_labels: int,
    min_labels: int = 20,
    confidence: float = 0.95,
) -> CalibratedRate | None:
    """Correct a detector's rate with human labels sampled separately by verdict.

    ``rate = raw * precision + (1 - raw) * miss_rate`` where *precision* is the share of
    flagged claims a human confirmed and *miss_rate* the share of unflagged claims a
    human found to be false. This is the stratified form of the usual judge correction:
    it stays unbiased when flagged claims are deliberately over-sampled for review,
    provided labels are random *within* each group.

    Returns None until both groups have ``min_labels``.
    """
    if min(flagged_labels, unflagged_labels) < min_labels:
        return None
    # Add-one smoothing keeps the variance non-zero when a group is unanimous.
    ppv_s = (flagged_correct + 1) / (flagged_labels + 2)
    miss_s = (unflagged_wrong + 1) / (unflagged_labels + 2)
    ppv = flagged_correct / flagged_labels
    miss = unflagged_wrong / unflagged_labels
    p = raw.rate
    p_s = (p * raw.n_effective + 1) / (raw.n_effective + 2)
    rate = p * ppv + (1 - p) * miss
    var = (
        (ppv - miss) ** 2 * p_s * (1 - p_s) / raw.n_effective
        + p**2 * ppv_s * (1 - ppv_s) / flagged_labels
        + (1 - p) ** 2 * miss_s * (1 - miss_s) / unflagged_labels
    )
    half = _z(confidence) * math.sqrt(var)
    return CalibratedRate(
        rate, max(0.0, rate - half), min(1.0, rate + half),
        ppv, miss, flagged_labels, unflagged_labels,
    )


@dataclass(frozen=True)
class EffectEstimate:
    """Difference-in-differences: change on treated prompts minus change on controls."""

    effect: float
    low: float
    high: float
    verdict: str  # improved | worsened | no_measurable_effect

    def to_dict(self) -> dict[str, float | str]:
        return {
            "effect": round(self.effect, 4),
            "low": round(self.low, 4),
            "high": round(self.high, 4),
            "verdict": self.verdict,
        }


def difference_in_differences(
    treated_before: RateEstimate,
    treated_after: RateEstimate,
    control_before: RateEstimate,
    control_after: RateEstimate,
    confidence: float = 0.95,
) -> EffectEstimate:
    """Effect of a correction on an error rate. Negative means fewer errors."""
    arms = (treated_before, treated_after, control_before, control_after)

    def variance(r: RateEstimate) -> float:
        p = (r.rate * r.n_effective + 1) / (r.n_effective + 2)
        return p * (1 - p) / r.n_effective

    effect = (treated_after.rate - treated_before.rate) - (
        control_after.rate - control_before.rate
    )
    half = _z(confidence) * math.sqrt(sum(variance(a) for a in arms))
    low, high = effect - half, effect + half
    verdict = "improved" if high < 0 else "worsened" if low > 0 else "no_measurable_effect"
    return EffectEstimate(effect, low, high, verdict)
