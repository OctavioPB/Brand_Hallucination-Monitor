"""Sequential change detection that can be checked after every scan.

``ErrorRateDetector`` is a Shiryaev-Roberts e-detector (Shin, Ramdas & Rinaldo,
arXiv:2203.03532) for a bounded mean. While the true per-scan error rate stays at or
below ``baseline``, the average number of scans before a false alarm is at least
``min_scans_between_false_alarms``, no matter how often the result is inspected.
"""
from __future__ import annotations

import math
from collections.abc import Sequence
from dataclasses import dataclass, field

# Bet sizes as fractions of the largest stake that keeps every factor positive.
_BET_FRACTIONS = (0.1, 0.25, 0.5, 0.75, 0.9)


@dataclass
class ErrorRateDetector:
    baseline: float
    min_scans_between_false_alarms: int = 200
    _sums: list[float] = field(default_factory=lambda: [0.0] * len(_BET_FRACTIONS))

    def __post_init__(self) -> None:
        self.baseline = min(max(self.baseline, 0.01), 0.99)

    @property
    def evidence(self) -> float:
        return sum(self._sums) / len(self._sums)

    def update(self, scan_rate: float) -> bool:
        """Add one scan's error rate in [0, 1]; return True when an alarm is due."""
        for i, fraction in enumerate(_BET_FRACTIONS):
            stake = fraction / self.baseline
            factor = 1 + stake * (scan_rate - self.baseline)
            self._sums[i] = (self._sums[i] + 1) * factor
        return self.evidence >= self.min_scans_between_false_alarms


def detect_increase(
    history: Sequence[float], baseline: float, min_scans_between_false_alarms: int = 200
) -> bool:
    """True when the *latest* scan is the one that raises the alarm.

    The detector restarts after each alarm so an old shift is not reported twice.
    """
    detector = ErrorRateDetector(baseline, min_scans_between_false_alarms)
    fired = False
    for rate in history:
        if fired:
            detector = ErrorRateDetector(baseline, min_scans_between_false_alarms)
        fired = detector.update(rate)
    return fired


def normalised_entropy(counts: Sequence[int]) -> float:
    """Spread of answers across meaning groups: 0 = all agree, 1 = all different.

    A simplified form of semantic entropy (Farquhar et al., Nature 2024) in which the
    groups come from claim verdicts instead of a separate clustering model.
    """
    total = sum(counts)
    if total <= 1:
        return 0.0
    entropy = -sum(c / total * math.log(c / total) for c in counts if c)
    return entropy / math.log(total)
