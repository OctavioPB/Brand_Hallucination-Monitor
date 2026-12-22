"""Run one probing scan for a brand: ask, verify, store, alert.

Uses a synchronous session because it runs inside a Celery task.
"""

from __future__ import annotations

import uuid
from collections import Counter, defaultdict
from dataclasses import asdict
from datetime import UTC, datetime, time, timedelta
from decimal import Decimal
from typing import Any

import structlog
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from apps.api.config import Settings
from apps.api.models.accuracy import ClaimFindingORM, CustomPromptORM
from apps.api.models.brand import BrandManifest, BrandORM
from apps.api.models.db import AlertORM
from apps.api.models.embedding_cost import EmbeddingCostORM
from apps.api.models.probe_result import ProbeResultORM
from apps.api.services.accuracy import answers_query, drifted_models, group_answers
from ml.hallucination.claims import Finding
from ml.hallucination.prober import BrandProber, ProbeAnswer, plan_tasks
from ml.hallucination.prompts import build_prompts
from ml.llm.client import LLMClient

logger = structlog.get_logger(__name__)

_DRIFT_HISTORY = timedelta(days=90)
_RANK = {"LOW": 1, "MEDIUM": 2, "HIGH": 3, "CRITICAL": 4}


class ScanConfigError(RuntimeError):
    """The scan cannot run until someone changes the configuration. Not worth retrying."""


def spent_today(session: Session, organization_id: str) -> Decimal:
    """Probing cost of an organization since midnight UTC."""
    midnight = datetime.combine(datetime.now(tz=UTC).date(), time(), UTC)
    total = session.scalar(
        select(func.sum(ProbeResultORM.cost_usd)).where(
            ProbeResultORM.organization_id == organization_id,
            ProbeResultORM.probed_at >= midnight,
        )
    )
    return Decimal(total or 0)


def _store(session: Session, brand: BrandORM, scan_id: uuid.UUID, answer: ProbeAnswer) -> None:
    task, completion, verification = answer.task, answer.completion, answer.verification
    probe = ProbeResultORM(
        id=uuid.uuid4(),
        brand_id=brand.id,
        organization_id=brand.organization_id,
        model_name=task.model,
        model_reported=completion.model_reported[:128],
        probe_prompt=task.prompt.text,
        llm_response=completion.text,
        tokens_input=completion.tokens_input + verification.tokens_input,
        tokens_output=completion.tokens_output + verification.tokens_output,
        cost_usd=answer.cost_usd,
        latency_ms=completion.latency_ms,
        # Errors about control subjects say nothing about the brand.
        hallucinations_detected=0
        if task.prompt.is_control
        else sum(f.is_error for f in verification.findings),
        dag_run_id=f"scan:{scan_id}",
        scan_job_id=scan_id,
        prompt_key=task.prompt.key,
        mode=task.mode,
        language=task.prompt.language,
        is_control=task.prompt.is_control,
        citations=[asdict(c) for c in completion.citations],
        verified_by=verification.method[:64],
        probed_at=datetime.now(tz=UTC),
    )
    session.add(probe)
    session.flush()  # the findings below reference this row
    session.add_all(
        ClaimFindingORM(
            organization_id=brand.organization_id,
            brand_id=brand.id,
            probe_result_id=probe.id,
            claim=f.claim,
            quote=f.quote,
            topic=f.topic,
            stance=f.stance,
            verdict=f.verdict,
            severity=f.severity,
            fact_id=f.fact_id,
            fact_statement=f.fact_statement,
            confused_with=f.confused_with,
        )
        for f in verification.findings
    )


def _alert(
    session: Session, brand: BrandORM, severity: str, alert_type: str, subject: str, detail: str
) -> AlertORM | None:
    """Create an alert unless the same one is still waiting to be acknowledged."""
    prefix = f"{subject[:600]}: "
    open_messages = session.scalars(
        select(AlertORM.message).where(
            AlertORM.brand_id == brand.id,
            AlertORM.alert_type == alert_type,
            AlertORM.acknowledged.is_(False),
        )
    )
    if any(m.startswith(prefix) for m in open_messages):
        return None
    alert = AlertORM(
        id=uuid.uuid4(),
        organization_id=brand.organization_id,
        brand_id=brand.id,
        severity=severity,
        alert_type=alert_type,
        message=(prefix + detail)[:1024],
        acknowledged=False,
        created_at=datetime.now(tz=UTC),
    )
    session.add(alert)
    return alert


def _error_alerts(
    session: Session, brand: BrandORM, errors: list[tuple[str, Finding]], asked: Counter[str]
) -> list[AlertORM]:
    groups: dict[str, list[tuple[str, Finding]]] = defaultdict(list)
    for model, f in errors:
        groups[f.fact_id or f"confused:{f.confused_with}"].append((model, f))
    alerts = []
    for group in groups.values():
        worst = max((f for _, f in group), key=lambda f: _RANK[f.severity or "LOW"])
        severity = worst.severity or "LOW"
        # A single mild slip is noise; a repeated or serious one is not.
        if severity == "LOW" or (severity == "MEDIUM" and len(group) < 2):
            continue
        if worst.confused_with:
            kind, subject = "identity_confusion", f"Confused with {worst.confused_with}"
        elif worst.verdict == "outdated":
            kind, subject = "outdated_fact", f"Outdated: “{worst.fact_statement}”"
        else:
            kind, subject = "contradicted_fact", f"Wrong answer on “{worst.fact_statement}”"
        by_model = Counter(model for model, _ in group)
        detail = ", ".join(f"{m} {k} times in {asked[m]} answers" for m, k in by_model.items())
        alert = _alert(session, brand, severity, kind, subject, f"{detail}. Example: {worst.quote}")
        if alert:
            alerts.append(alert)
    return alerts


def run_probe_scan(
    session: Session,
    brand: BrandORM,
    scan_id: uuid.UUID,
    settings: Settings,
    client: LLMClient,
    *,
    weekly: bool,
) -> tuple[dict[str, Any], list[AlertORM]]:
    """Probe every configured model and return ``(summary, new alerts)``.

    Answers are committed batch by batch. Running it again with the same ``scan_id``
    continues where it stopped instead of paying for the same answers twice.
    """
    if not brand.manifest:
        raise ScanConfigError("The brand has no manifest, so answers cannot be checked")
    configured = settings.probe_models(weekly)
    models = [m for m in configured if client.supports(m)]
    if not models:
        raise ScanConfigError(f"No API key for any configured model: {', '.join(configured)}")

    manifest = BrandManifest(**brand.manifest)
    previous_scans = session.scalar(
        select(func.count(func.distinct(ProbeResultORM.scan_job_id))).where(
            ProbeResultORM.brand_id == brand.id, ProbeResultORM.scan_job_id != scan_id
        )
    )
    custom = session.scalars(
        select(CustomPromptORM).where(
            CustomPromptORM.brand_id == brand.id, CustomPromptORM.is_active.is_(True)
        )
    )
    prompts = build_prompts(
        brand.name,
        manifest,
        scan_index=previous_scans or 0,
        custom=[(str(p.id), p.language, p.text, p.topic) for p in custom],
    )
    planned = plan_tasks(
        prompts,
        models,
        samples=settings.probe_samples,
        search_models=models if weekly and settings.probe_weekly_search else (),
    )
    done = Counter(
        session.execute(
            select(ProbeResultORM.prompt_key, ProbeResultORM.model_name, ProbeResultORM.mode).where(
                ProbeResultORM.scan_job_id == scan_id
            )
        ).tuples()
    )
    tasks = []
    for task in planned:
        key = (task.prompt.key, task.model, task.mode)
        if done[key]:
            done[key] -= 1
        else:
            tasks.append(task)

    limit = Decimal(str(settings.max_daily_probe_cost_usd))
    prober = BrandProber(client, settings.judge_model)
    errors: list[tuple[str, Finding]] = []
    asked: Counter[str] = Counter()
    methods: set[str] = set()
    cost: dict[str, Decimal] = defaultdict(Decimal)
    stored = attempted = 0
    for batch in prober.run(tasks, lambda: spent_today(session, brand.organization_id) < limit):
        attempted += 1
        for answer in batch:
            _store(session, brand, scan_id, answer)
            stored += 1
            model = answer.task.model
            cost[model] += answer.cost_usd
            methods.add(answer.verification.method)
            if not answer.task.prompt.is_control:
                asked[model] += 1
                errors += [(model, f) for f in answer.verification.findings if f.is_error]
        session.commit()
    if attempted and not stored:
        raise RuntimeError("Every question failed; check the API keys and the provider status")

    for model, amount in cost.items():
        session.add(
            EmbeddingCostORM(
                dag_run_id=f"scan:{scan_id}",
                model=model,
                job_type="llm_probe",
                cost_usd=amount,
                org_id=brand.organization_id,
            )
        )

    alerts = _error_alerts(session, brand, errors, asked)
    since = datetime.now(tz=UTC) - _DRIFT_HISTORY
    history = group_answers(session.execute(answers_query(brand.organization_id, brand.id, since)))
    for d in drifted_models(history, scan_id):
        cause = (
            "control questions got worse too, so the model itself probably changed"
            if d["model_wide"]
            else "control questions did not, so the change is specific to this brand"
        )
        alert = _alert(
            session,
            brand,
            "MEDIUM" if d["model_wide"] else "HIGH",
            "accuracy_drift",
            f"More wrong answers from {d['model']}",
            f"{d['wrong']} of {d['answers']} in the last scan; {cause}.",
        )
        if alert:
            alerts.append(alert)
    session.commit()

    summary = {
        "models": models,
        "models_without_key": [m for m in configured if m not in models],
        "answers": stored,
        "planned": len(tasks),
        "complete": stored == len(tasks),
        "wrong_claims": len(errors),
        "verified_by": sorted(methods),
        "cost_usd": float(sum(cost.values())),
        "alerts": len(alerts),
    }
    logger.info("Probe scan finished", brand_id=str(brand.id), scan_id=str(scan_id), **summary)
    return summary, alerts
