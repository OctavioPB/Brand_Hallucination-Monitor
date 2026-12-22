"""DAG: dag_llm_probing — creates the daily answer accuracy scan of every brand.

Schedule: 04:00 UTC daily.

The work runs in the Celery worker (task ``scan.run_scan_job``), the same code as an
on-demand scan. This DAG only inserts scan jobs and queues them, so Airflow does not need
the application packages. Budgets, model choice and alerts are handled by the worker.
"""
from __future__ import annotations

import logging
import os
import re
from datetime import datetime

from airflow.decorators import dag, task

logger = logging.getLogger(__name__)

_DB_URL = os.environ.get("DATABASE_URL_SYNC") or os.environ.get("DATABASE_URL", "")
_BROKER_URL = os.environ.get("CELERY_BROKER_URL", "redis://redis:6379/1")


@dag(
    dag_id="dag_llm_probing",
    schedule="0 4 * * *",
    start_date=datetime(2026, 5, 1),
    catchup=False,
    max_active_runs=1,
    tags=["accuracy", "probing"],
    doc_md=__doc__,
)
def dag_llm_probing() -> None:
    @task()
    def create_scan_jobs() -> list[str]:
        """Insert one job per brand with a manifest, unless one is already waiting."""
        import psycopg2

        conn = psycopg2.connect(re.sub(r"^postgres(?:ql)?\+\w+://", "postgresql://", _DB_URL))
        try:
            with conn, conn.cursor() as cur:
                cur.execute(
                    """
                    INSERT INTO scan_jobs (id, brand_id, job_type, status)
                    SELECT gen_random_uuid(), b.id, 'llm_probe', 'pending'
                    FROM brands b
                    LEFT JOIN organizations o ON o.slug = b.organization_id
                    WHERE b.manifest IS NOT NULL
                      AND NOT COALESCE(o.is_demo, false)
                      AND NOT EXISTS (
                        SELECT 1 FROM scan_jobs s
                        WHERE s.brand_id = b.id
                          AND s.job_type IN ('llm_probe', 'llm_probe_weekly', 'full')
                          AND s.status IN ('pending', 'running')
                          AND s.created_at > now() - interval '12 hours'
                      )
                    RETURNING id::text
                    """
                )
                job_ids = [row[0] for row in cur.fetchall()]
        finally:
            conn.close()
        logger.info("Created %d scan jobs", len(job_ids))
        return job_ids

    @task()
    def queue_scan_jobs(job_ids: list[str]) -> int:
        from celery import Celery

        app = Celery(broker=_BROKER_URL)
        for job_id in job_ids:
            app.send_task("scan.run_scan_job", args=[job_id, "llm_probe"])
        return len(job_ids)

    queue_scan_jobs(create_scan_jobs())


dag_llm_probing()
