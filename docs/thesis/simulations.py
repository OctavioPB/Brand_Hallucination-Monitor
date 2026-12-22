"""Simulations quoted in the thesis. They test the statistics code, not any AI model.

    python docs/thesis/simulations.py

Answers are drawn from a beta-binomial model: each question has its own error rate, so
answers to one question resemble each other. Seeds are fixed. Takes about a minute.
"""

from __future__ import annotations

import json
import random
import sys
from pathlib import Path
from statistics import NormalDist

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from ml.stats.monitoring import ErrorRateDetector  # noqa: E402
from ml.stats.rates import (  # noqa: E402
    RateEstimate,
    calibrated_rate,
    clustered_rate,
    difference_in_differences,
    wilson_interval,
)


def draw(rng: random.Random, p: float, rho: float, questions: int, samples: int):
    """(errors, answers) per question with intra-question correlation ``rho``."""
    out = []
    for _ in range(questions):
        q = p if rho == 0 else rng.betavariate(p * (1 - rho) / rho, (1 - p) * (1 - rho) / rho)
        out.append((sum(rng.random() < q for _ in range(samples)), samples))
    return out


# Two-sided 95% Student t quantiles for 6 and 29 degrees of freedom (questions - 1).
_T95 = {7: 2.447, 30: 2.045}


def coverage(p: float, rho: float, questions: int, samples: int, reps: int = 4000):
    """Real coverage of: plain Wilson, the product's interval, and the same with a t quantile."""
    rng = random.Random(1)
    naive = robust = student = 0
    level = 2 * NormalDist().cdf(_T95[questions]) - 1
    for _ in range(reps):
        data = draw(rng, p, rho, questions, samples)
        k, n = sum(a for a, _ in data), sum(b for _, b in data)
        low, high = wilson_interval(k, n)
        naive += low <= p <= high
        est = clustered_rate(data)
        robust += est.low <= p <= est.high
        wide = clustered_rate(data, confidence=level)
        student += wide.low <= p <= wide.high
    return tuple(round(x / reps, 3) for x in (naive, robust, student))


def alarms(true: float, baseline: float, answers: int, limit: int, reps: int = 400):
    """Median and mean scans until an alarm, capped at ``limit``."""
    rng = random.Random(2)
    times = []
    for _ in range(reps):
        d, t = ErrorRateDetector(baseline), 0
        while t < limit:
            t += 1
            if d.update(sum(rng.random() < true for _ in range(answers)) / answers):
                break
        times.append(t)
    times.sort()
    return {
        "median": times[reps // 2],
        "mean": round(sum(times) / reps, 1),
        "capped": round(sum(t == limit for t in times) / reps, 3),
    }


def threshold_alarms(true: float, threshold: float, answers: int, limit: int, reps: int = 400):
    rng = random.Random(3)
    times = []
    for _ in range(reps):
        t = 0
        while t < limit:
            t += 1
            if sum(rng.random() < true for _ in range(answers)) / answers > threshold:
                break
        times.append(t)
    times.sort()
    return {"median": times[reps // 2], "mean": round(sum(times) / reps, 1)}


def calibration(true: float, sens: float, spec: float, n: int, labels: int, reps: int = 3000):
    rng = random.Random(4)
    raw_mean = cal_mean = covered = used = 0.0
    for _ in range(reps):
        flagged_true = flagged_false = missed = clean = 0
        for _ in range(n):
            wrong = rng.random() < true
            flag = rng.random() < (sens if wrong else 1 - spec)
            if flag:
                flagged_true, flagged_false = flagged_true + wrong, flagged_false + (not wrong)
            else:
                missed, clean = missed + wrong, clean + (not wrong)
        f, u = flagged_true + flagged_false, missed + clean
        if f == 0:
            continue
        lf, lu = min(labels, f), min(labels, u)
        fc = sum(rng.sample([1] * flagged_true + [0] * flagged_false, lf))
        uw = sum(rng.sample([1] * missed + [0] * clean, lu))
        low, high = wilson_interval(f, n)
        c = calibrated_rate(
            RateEstimate(f / n, low, high, f, n, n),
            flagged_correct=fc,
            flagged_labels=lf,
            unflagged_wrong=uw,
            unflagged_labels=lu,
        )
        if c is None:
            continue
        used += 1
        raw_mean += f / n
        cal_mean += c.rate
        covered += c.low <= true <= c.high
    return {
        "raw": round(raw_mean / used, 3),
        "corrected": round(cal_mean / used, 3),
        "coverage": round(covered / used, 3),
        "usable": round(used / reps, 3),
    }


def did(before: float, after: float, drift: float, questions: int, samples: int, reps: int = 3000):
    """Share of runs with each verdict. ``drift`` is a change shared with the controls."""
    rng = random.Random(5)
    out = {"improved": 0, "worsened": 0, "no_measurable_effect": 0}
    for _ in range(reps):
        arms = [
            clustered_rate(draw(rng, p, 0.0, questions, samples))
            for p in (before, after + drift, 0.10, 0.10 + drift)
        ]
        out[difference_in_differences(*arms).verdict] += 1
    return {k: round(v / reps, 3) for k, v in out.items()}


def main() -> None:
    result = {
        "coverage": {
            f"p={p} rho={rho} {q}x{s}": coverage(p, rho, q, s)
            for p, rho, q, s in [
                (0.1, 0.0, 7, 12),
                (0.1, 0.2, 7, 12),
                (0.1, 0.5, 7, 12),
                (0.1, 0.2, 30, 12),
                (0.1, 0.5, 30, 12),
                (0.3, 0.5, 7, 12),
                (0.3, 0.5, 30, 12),
            ]
        },
        "detector": {
            "no change, 10% -> 10%": alarms(0.10, 0.10, 21, 2000, 200),
            "10% -> 15%": alarms(0.15, 0.10, 21, 2000),
            "10% -> 20%": alarms(0.20, 0.10, 21, 2000),
            "10% -> 30%": alarms(0.30, 0.10, 21, 2000),
            "fixed threshold 20%, no change": threshold_alarms(0.10, 0.20, 21, 2000),
            "fixed threshold 20%, 10% -> 20%": threshold_alarms(0.20, 0.20, 21, 2000),
            "baseline at upper bound 17%, true 10% -> 20%": alarms(0.20, 0.17, 21, 2000),
        },
        "calibration": {
            "true 13%, 85/90, 20 labels": calibration(0.1333, 0.85, 0.90, 400, 20),
            "true 13%, 85/90, 100 labels": calibration(0.1333, 0.85, 0.90, 400, 100),
        },
        "did": {
            f"{q}x{s} {b:.0%}->{a:.0%} drift {d:+.0%}": did(b, a, d, q, s)
            for b, a, d, q, s in [
                (0.3, 0.3, 0.0, 9, 12),
                (0.3, 0.3, 0.15, 9, 12),
                (0.3, 0.15, 0.0, 9, 12),
                (0.3, 0.05, 0.0, 9, 12),
                (0.3, 0.15, 0.0, 9, 36),
            ]
        },
    }
    print(json.dumps(result, indent=1))


if __name__ == "__main__":
    main()
