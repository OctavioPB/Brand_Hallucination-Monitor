"""Answer accuracy metrics, shared by the API and the scan worker.

Everything is computed from verified answers (`verified_by` set). The headline metric is
the share of answers with at least one wrong claim, with an interval that accounts for
repeated answers to the same question being correlated.
"""

from __future__ import annotations

import uuid
from collections import Counter, defaultdict
from collections.abc import Callable, Iterable, Sequence
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from typing import Any

from sqlalchemy import Select, select

from apps.api.models.accuracy import ClaimFindingORM
from apps.api.models.probe_result import ProbeResultORM
from ml.hallucination.claims import ERROR_VERDICTS
from ml.stats.monitoring import detect_increase, normalised_entropy
from ml.stats.rates import (
    CalibratedRate,
    EffectEstimate,
    RateEstimate,
    benjamini_hochberg,
    calibrated_rate,
    clustered_rate,
    difference_in_differences,
    two_rate_p_value,
    wilson_interval,
)

# Below this an interval is too wide to be worth showing as a trend or an effect.
MIN_ANSWERS = 20
_BASELINE_SCANS = 5


@dataclass(frozen=True)
class Claim:
    verdict: str
    topic: str | None
    stance: int
    fact_id: str | None
    confused_with: str | None

    @property
    def is_error(self) -> bool:
        return self.verdict in ERROR_VERDICTS


@dataclass
class Answer:
    model: str
    mode: str
    prompt_key: str
    is_control: bool
    scan_id: uuid.UUID | None
    at: datetime
    claims: list[Claim] = field(default_factory=list)

    @property
    def errors(self) -> frozenset[str]:
        return frozenset(
            c.fact_id or f"confused:{c.confused_with}" for c in self.claims if c.is_error
        )


def answers_query(
    organization_id: str, brand_id: uuid.UUID, since: datetime | None = None
) -> Select[*tuple[Any, ...]]:
    """One row per claim, or one row with NULL claim columns for answers without claims."""
    p, c = ProbeResultORM, ClaimFindingORM
    query = (
        select(
            p.id,
            p.model_name,
            p.mode,
            p.prompt_key,
            p.is_control,
            p.scan_job_id,
            p.probed_at,
            c.verdict,
            c.topic,
            c.stance,
            c.fact_id,
            c.confused_with,
        )
        .outerjoin(c, c.probe_result_id == p.id)
        .where(
            p.brand_id == brand_id,
            p.organization_id == organization_id,
            p.verified_by.is_not(None),
        )
        .order_by(p.probed_at)
    )
    return query.where(p.probed_at >= since) if since else query


def group_answers(rows: Iterable[Any]) -> list[Answer]:
    answers: dict[uuid.UUID, Answer] = {}
    for r in rows:
        answer = answers.get(r.id)
        if answer is None:
            at = r.probed_at if r.probed_at.tzinfo else r.probed_at.replace(tzinfo=UTC)
            answer = answers[r.id] = Answer(
                r.model_name, r.mode, r.prompt_key or "", r.is_control, r.scan_job_id, at
            )
        if r.verdict is not None:
            answer.claims.append(Claim(r.verdict, r.topic, r.stance, r.fact_id, r.confused_with))
    return list(answers.values())


def error_rate(
    answers: Iterable[Answer], is_error: Callable[[Answer], bool] = lambda a: bool(a.errors)
) -> RateEstimate | None:
    """Share of answers with an error, clustered by question."""
    clusters: dict[str, list[int]] = defaultdict(lambda: [0, 0])
    for a in answers:
        clusters[a.prompt_key][0] += is_error(a)
        clusters[a.prompt_key][1] += 1
    return clustered_rate([(k, n) for k, n in clusters.values()])


def _claim_rate(
    answers: Iterable[Answer], hit: Callable[[Claim], bool], counts: Callable[[Claim], bool]
) -> RateEstimate | None:
    clusters: dict[str, list[int]] = defaultdict(lambda: [0, 0])
    for a in answers:
        relevant = [c for c in a.claims if counts(c)]
        clusters[a.prompt_key][0] += sum(map(hit, relevant))
        clusters[a.prompt_key][1] += len(relevant)
    return clustered_rate([(k, n) for k, n in clusters.values()])


def perception(answers: Sequence[Answer]) -> list[dict[str, Any]]:
    """How answers portray the brand per topic: positive share of claims that take a side."""
    topics = sorted({c.topic for a in answers for c in a.claims if c.topic})
    result = []
    for topic in topics:
        rate = _claim_rate(
            answers,
            lambda c: c.stance > 0,
            lambda c, topic=topic: c.topic == topic and c.stance != 0,  # type: ignore[misc]
        )
        if rate:
            result.append({"topic": topic, "positive_share": rate.to_dict()})
    return result


def diagnose(answers: Sequence[Answer]) -> list[dict[str, Any]]:
    """Per question and model: is the error repeated, or is the model guessing?

    A repeated error usually comes from what the model learned or read, so the fix is at
    the source. Answers that change every time suggest the model lacks the information, so
    the fix is to publish it clearly. Needs at least three answers.
    """
    groups: dict[tuple[str, str, str], list[Answer]] = defaultdict(list)
    for a in answers:
        groups[(a.model, a.mode, a.prompt_key)].append(a)
    result = []
    for (model, mode, prompt_key), group in groups.items():
        wrong = sum(bool(a.errors) for a in group)
        if len(group) < 3 or not wrong:
            continue
        variants = Counter(a.errors for a in group)
        repeated, count = Counter(e for a in group for e in a.errors).most_common(1)[0]
        result.append(
            {
                "model": model,
                "mode": mode,
                "prompt_key": prompt_key,
                "answers": len(group),
                "wrong_answers": wrong,
                "variation": round(normalised_entropy(list(variants.values())), 3),
                "main_error": repeated,
                "diagnosis": "repeated_error" if count / len(group) >= 0.6 else "unstable_answers",
            }
        )
    return sorted(result, key=lambda r: -r["wrong_answers"] / r["answers"])


def changes(
    answers: Sequence[Answer], now: datetime | None = None, days: int = 7
) -> list[dict[str, Any]]:
    """Error rate of the last ``days`` against the ``days`` before, per model.

    Significance is corrected for looking at several models at once (Benjamini-Hochberg).
    Only questions asked in both periods count, so a changed question set is not a change.
    """
    now = now or datetime.now(tz=UTC)
    recent, prior = now - timedelta(days=days), now - timedelta(days=2 * days)
    rows: list[dict[str, Any]] = []
    p_values: list[float] = []
    for model, mode in sorted({(a.model, a.mode) for a in answers if not a.is_control}):
        mine = [a for a in answers if (a.model, a.mode) == (model, mode) and not a.is_control]
        after, before = _same_questions(
            [a for a in mine if a.at >= recent], [a for a in mine if prior <= a.at < recent]
        )
        new, old = error_rate(after), error_rate(before)
        if not new or not old or min(new.n, old.n) < MIN_ANSWERS:
            continue
        rows.append({"model": model, "mode": mode, "before": old.to_dict(), "after": new.to_dict()})
        p_values.append(two_rate_p_value(new, old))
    for row, p, significant in zip(rows, p_values, benjamini_hochberg(p_values), strict=True):
        row["p_value"], row["significant"] = round(p, 4), significant
    return rows


def _same_questions(a: Sequence[Answer], b: Sequence[Answer]) -> tuple[list[Answer], list[Answer]]:
    def key(x: Answer) -> tuple[str, str, str]:
        return x.model, x.mode, x.prompt_key

    shared = {key(x) for x in a} & {key(x) for x in b}
    return [x for x in a if key(x) in shared], [x for x in b if key(x) in shared]


def drifted_models(answers: Sequence[Answer], latest_scan: uuid.UUID) -> list[dict[str, Any]]:
    """Models whose error rate has risen, as of ``latest_scan``.

    ``model_wide`` is True when control questions got worse as well, which points to a
    change in the model itself. Uses fixed core questions without web search.
    """

    def rates(model: str, control: bool) -> list[tuple[uuid.UUID, int, int]]:
        scans: dict[uuid.UUID, list[int]] = {}
        for a in answers:
            if a.model != model or a.is_control != control or a.mode != "api" or not a.scan_id:
                continue
            if not control and not is_core(a.prompt_key):
                continue
            counts = scans.setdefault(a.scan_id, [0, 0])
            counts[0] += bool(a.errors)
            counts[1] += 1
        return [(scan, k, n) for scan, (k, n) in scans.items()]

    def rising(series: list[tuple[uuid.UUID, int, int]]) -> bool:
        if len(series) <= _BASELINE_SCANS or series[-1][0] != latest_scan:
            return False
        first = series[:_BASELINE_SCANS]
        # Upper bound, not the average: a lucky first week must not cause alarms later.
        _, baseline = wilson_interval(sum(k for _, k, _ in first), sum(n for _, _, n in first))
        return detect_increase([k / n for _, k, n in series[_BASELINE_SCANS:]], baseline)

    result = []
    for model in sorted({a.model for a in answers}):
        series = rates(model, control=False)
        if rising(series):
            _, k, n = series[-1]
            result.append(
                {"model": model, "wrong": k, "answers": n, "model_wide": rising(rates(model, True))}
            )
    return result


def is_core(prompt_key: str) -> bool:
    from ml.hallucination.prompts import LIBRARY

    name = prompt_key.split(":")[0]
    return name == "custom" or any(t.key == name and t.group == "core" for t in LIBRARY)


def correction_effect(
    answers: Sequence[Answer], fact_id: str, applied_at: datetime, days: int = 28
) -> dict[str, Any]:
    """Did the error about ``fact_id`` become rarer after a correction?

    Change on brand questions minus change on control questions. All brand questions count,
    not only those that failed before: picking the failures would show an improvement by
    regression to the mean alone.
    """
    if applied_at.tzinfo is None:
        applied_at = applied_at.replace(tzinfo=UTC)
    window = timedelta(days=days)
    before = [a for a in answers if applied_at - window <= a.at < applied_at]
    after = [a for a in answers if applied_at <= a.at < applied_at + window]
    after, before = _same_questions(after, before)

    def rate(group: Sequence[Answer], control: bool) -> RateEstimate | None:
        return error_rate(
            [a for a in group if a.is_control == control],
            (lambda a: bool(a.errors)) if control else (lambda a: fact_id in a.errors),
        )

    treated = rate(before, False), rate(after, False)
    control = rate(before, True), rate(after, True)
    arms = (*treated, *control)
    counts = {
        "answers_before": treated[0].n if treated[0] else 0,
        "answers_after": treated[1].n if treated[1] else 0,
    }
    if any(a is None or a.n < MIN_ANSWERS for a in arms):
        return {**counts, "verdict": "not_enough_data", "needed_per_period": MIN_ANSWERS}
    effect: EffectEstimate = difference_in_differences(*arms)  # type: ignore[arg-type]
    return {
        **counts,
        "before": treated[0].to_dict(),  # type: ignore[union-attr]
        "after": treated[1].to_dict(),  # type: ignore[union-attr]
        **effect.to_dict(),
    }


@dataclass(frozen=True)
class LabelCounts:
    flagged_false: int = 0
    flagged: int = 0
    unflagged_false: int = 0
    unflagged: int = 0


def claim_accuracy(answers: Sequence[Answer], labels: LabelCounts) -> dict[str, Any]:
    """Share of claims flagged as wrong, raw and corrected with human reviews."""
    raw = _claim_rate(answers, lambda c: c.is_error, lambda c: True)
    corrected: CalibratedRate | None = None
    if raw:
        corrected = calibrated_rate(
            raw,
            flagged_correct=labels.flagged_false,
            flagged_labels=labels.flagged,
            unflagged_wrong=labels.unflagged_false,
            unflagged_labels=labels.unflagged,
        )
    return {
        "raw": raw.to_dict() if raw else None,
        "corrected": corrected.to_dict() if corrected else None,
        "reviews": {"flagged": labels.flagged, "unflagged": labels.unflagged, "needed": 20},
    }
