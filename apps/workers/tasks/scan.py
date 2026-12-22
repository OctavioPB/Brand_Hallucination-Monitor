"""Celery task that runs a scan job created by POST /api/v1/scan-jobs or the daily DAG."""

from __future__ import annotations

import asyncio
import uuid
from collections import defaultdict
from datetime import UTC, datetime
from typing import Any

import structlog
from celery import shared_task
from sqlalchemy import create_engine, func, select
from sqlalchemy.orm import Session

from apps.api.config import Settings, get_settings
from apps.api.models.accuracy import ClaimFindingORM
from apps.api.models.brand import BrandORM
from apps.api.models.probe_result import ProbeResultORM
from apps.api.models.scan_job import ScanJobORM, ScanJobStatus, ScanJobType
from apps.workers.services.probe_pipeline import ScanConfigError, run_probe_scan
from ml.db import libpq_dsn
from ml.hallucination.claims import ERROR_VERDICTS
from ml.llm.client import LLMClient

logger = structlog.get_logger(__name__)

_SUNDAY = 7  # ISO weekday
_PROBING = (ScanJobType.FULL, ScanJobType.LLM_PROBE, ScanJobType.LLM_PROBE_WEEKLY)


def is_weekly(job_type: str, now: datetime | None = None) -> bool:
    """The weekly scan adds models and web search. Runs on Sundays or on request."""
    now = now or datetime.now(tz=UTC)
    return job_type == ScanJobType.LLM_PROBE_WEEKLY or now.isoweekday() == _SUNDAY


async def _deliver_alerts(alert_ids: list[uuid.UUID], settings: Settings) -> None:
    from sqlalchemy.ext.asyncio import AsyncSession, create_async_engine
    from sqlalchemy.pool import NullPool

    from apps.api.models.db import AlertORM
    from apps.api.services.alert_dispatcher import AlertDispatcher

    # Own engine: the API's pool belongs to a different event loop.
    engine = create_async_engine(settings.database_url, poolclass=NullPool)
    try:
        async with AsyncSession(engine, expire_on_commit=False) as db:
            dispatcher = AlertDispatcher(db, settings)
            for alert in await db.scalars(select(AlertORM).where(AlertORM.id.in_(alert_ids))):
                await dispatcher.dispatch(alert)
    finally:
        await engine.dispose()


def _write_graph(session: Session, scan_id: uuid.UUID, settings: Settings) -> None:
    """Mirror wrong claims to Neo4j, which feeds the graph endpoints."""
    from apps.api.graph.client import Neo4jClient
    from apps.api.graph.queries import write_hallucination_to_graph

    rows = (
        session.execute(
            select(ClaimFindingORM, ProbeResultORM.model_name)
            .join(ProbeResultORM, ProbeResultORM.id == ClaimFindingORM.probe_result_id)
            .where(
                ProbeResultORM.scan_job_id == scan_id,
                ProbeResultORM.is_control.is_(False),
                ClaimFindingORM.verdict.in_(ERROR_VERDICTS),
            )
        )
        .tuples()
        .all()
    )
    if not rows:
        return
    asked = dict(
        session.execute(
            select(ProbeResultORM.model_name, func.count())
            .where(ProbeResultORM.scan_job_id == scan_id, ProbeResultORM.is_control.is_(False))
            .group_by(ProbeResultORM.model_name)
        )
        .tuples()
        .all()
    )
    # An answer can repeat an error, so count distinct answers per error and model.
    wrong: dict[tuple[str, str], set[uuid.UUID]] = defaultdict(set)
    examples: dict[tuple[str, str], ClaimFindingORM] = {}
    for f, model in rows:
        key = (model, f.fact_id or f"confused_with:{f.confused_with}")
        wrong[key].add(f.probe_result_id)
        examples[key] = f
    with Neo4jClient(settings.neo4j_uri, settings.neo4j_user, settings.neo4j_password) as graph:
        for (model, slug), f in examples.items():
            write_hallucination_to_graph(
                graph,
                brand_id=str(f.brand_id),
                attribute_slug=slug,
                attribute_text=f.fact_statement or f"Confused with {f.confused_with}",
                model_name=model,
                confidence=len(wrong[(model, slug)]) / asked[model],  # share of answers
            )


def execute_scan(session: Session, job: ScanJobORM, settings: Settings) -> dict[str, Any]:
    """Do the work of one job and return what was done."""
    brand = session.get(BrandORM, job.brand_id)
    if brand is None:
        raise ScanConfigError("The brand no longer exists")
    result: dict[str, Any] = {}

    if job.job_type in (ScanJobType.FULL, ScanJobType.EMBEDDING_REFRESH):
        from apps.workers.tasks.embedding import score_brand_sps

        score_brand_sps.delay(str(brand.id), dag_run_id=f"scan:{job.id}")
        result["media_association"] = "queued"
    if job.job_type == ScanJobType.COMPETITOR_BENCHMARK:
        result["competitor_benchmark"] = "runs daily from Airflow; nothing to do on demand"

    if job.job_type in _PROBING:
        client = LLMClient(
            openai_api_key=settings.openai_api_key,
            gemini_api_key=settings.gemini_api_key,
            anthropic_api_key=settings.anthropic_api_key,
        )
        summary, alerts = run_probe_scan(
            session, brand, job.id, settings, client, weekly=is_weekly(job.job_type)
        )
        result["llm_probe"] = summary
        # Delivery and the graph copy are extras: their failure must not fail the scan.
        try:
            if alerts:
                asyncio.run(_deliver_alerts([a.id for a in alerts], settings))
        except Exception:
            logger.exception("Alert delivery failed", job_id=str(job.id))
        try:
            _write_graph(session, job.id, settings)
        except Exception as exc:
            logger.warning("Graph update skipped", job_id=str(job.id), error=type(exc).__name__)
    return result


@shared_task(name="scan.run_scan_job", bind=True, max_retries=2)
def run_scan_job(self: Any, job_id: str, job_type: str | None = None) -> dict[str, Any]:
    """Run a scan job. ``job_type`` is accepted for old queued messages; the row decides."""
    settings = get_settings()
    dsn = libpq_dsn(settings.database_url_sync).replace("postgresql://", "postgresql+psycopg2://")
    engine = create_engine(dsn, pool_pre_ping=True)
    try:
        with Session(engine, expire_on_commit=False) as session:
            job = session.get(ScanJobORM, uuid.UUID(job_id))
            if job is None or job.status in (ScanJobStatus.COMPLETED, ScanJobStatus.CANCELLED):
                return {"status": "skipped"}
            job.status = ScanJobStatus.RUNNING
            job.started_at = job.started_at or datetime.now(tz=UTC)
            session.commit()
            try:
                result = execute_scan(session, job, settings)
            except Exception as exc:
                session.rollback()
                final = isinstance(exc, ScanConfigError) or self.request.retries >= self.max_retries
                job.status = ScanJobStatus.FAILED if final else ScanJobStatus.PENDING
                job.error_message = str(exc)[:2000]
                job.completed_at = datetime.now(tz=UTC) if final else None
                session.commit()
                logger.exception("Scan job failed", job_id=job_id, will_retry=not final)
                if final:
                    return {"status": "failed", "error": job.error_message}
                raise self.retry(exc=exc, countdown=60) from exc
            job.status = ScanJobStatus.COMPLETED
            job.error_message = None
            job.result = result
            job.completed_at = datetime.now(tz=UTC)
            session.commit()
            return result
    finally:
        engine.dispose()
