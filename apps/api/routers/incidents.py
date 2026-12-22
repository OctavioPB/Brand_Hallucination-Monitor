"""Incident files: evidence of a wrong AI statement and what was done about it.

Entries are append-only and hash-chained. The export is technical documentation of what
was observed and when; it is not a legal opinion.
"""

from __future__ import annotations

import base64
import uuid
from datetime import UTC, datetime
from typing import Annotated, Any

import structlog
from fastapi import APIRouter, Depends, HTTPException, status
from fastapi.concurrency import run_in_threadpool
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from apps.api.auth.context import OrgContextDep
from apps.api.config import get_settings
from apps.api.database import get_db
from apps.api.models.accuracy import (
    ClaimFindingORM,
    Incident,
    IncidentCreate,
    IncidentEventCreate,
    IncidentEventORM,
    IncidentORM,
)
from apps.api.models.probe_result import ProbeResultORM
from apps.api.routers.brands import _get_brand_or_404
from ml.safety.evidence import GENESIS, event_hash, request_timestamp, verify_chain

logger = structlog.get_logger(__name__)

router = APIRouter(prefix="/api/v1/brands/{brand_id}/incidents", tags=["incidents"])

DbDep = Annotated[AsyncSession, Depends(get_db)]
_RANK = {"LOW": 1, "MEDIUM": 2, "HIGH": 3, "CRITICAL": 4}
_STATUS_AFTER = {"notice": "notified", "resolved": "resolved", "reopened": "open"}


async def _get_incident(
    db: AsyncSession, org_ctx: OrgContextDep, brand_id: uuid.UUID, incident_id: uuid.UUID
) -> IncidentORM:
    incident = await db.scalar(
        select(IncidentORM).where(
            IncidentORM.id == incident_id,
            IncidentORM.brand_id == brand_id,
            IncidentORM.organization_id == org_ctx.organization_id,
        )
    )
    if incident is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Incident not found")
    return incident


async def _events(db: AsyncSession, incident_id: uuid.UUID) -> list[IncidentEventORM]:
    rows = await db.scalars(
        select(IncidentEventORM)
        .where(IncidentEventORM.incident_id == incident_id)
        .order_by(IncidentEventORM.seq)
    )
    return list(rows)


def _next_event(
    incident_id: uuid.UUID, last: IncidentEventORM | None, event_type: str, payload: dict[str, Any]
) -> IncidentEventORM:
    seq = last.seq + 1 if last else 1
    prev_hash = last.hash if last else GENESIS
    created_at = datetime.now(tz=UTC).isoformat()
    return IncidentEventORM(
        id=uuid.uuid4(),
        incident_id=incident_id,
        seq=seq,
        event_type=event_type,
        payload=payload,
        created_at=created_at,
        prev_hash=prev_hash,
        hash=event_hash(prev_hash, seq, event_type, created_at, payload),
    )


@router.get("", response_model=list[Incident])
async def list_incidents(brand_id: uuid.UUID, org_ctx: OrgContextDep, db: DbDep) -> list[Incident]:
    await _get_brand_or_404(brand_id, org_ctx, db)
    rows = await db.scalars(
        select(IncidentORM)
        .where(IncidentORM.brand_id == brand_id)
        .order_by(IncidentORM.created_at.desc())
    )
    return [Incident.model_validate(i) for i in rows]


@router.post("", response_model=Incident, status_code=status.HTTP_201_CREATED)
async def create_incident(
    brand_id: uuid.UUID, payload: IncidentCreate, org_ctx: OrgContextDep, db: DbDep
) -> Incident:
    """Open an incident from one or more claims, copying the full answers as evidence."""
    await _get_brand_or_404(brand_id, org_ctx, db)
    wanted = set(payload.finding_ids)
    rows = (
        (
            await db.execute(
                select(ClaimFindingORM, ProbeResultORM)
                .join(ProbeResultORM, ProbeResultORM.id == ClaimFindingORM.probe_result_id)
                .where(
                    ClaimFindingORM.id.in_(wanted),
                    ClaimFindingORM.brand_id == brand_id,
                    ClaimFindingORM.organization_id == org_ctx.organization_id,
                )
                .order_by(ProbeResultORM.probed_at, ClaimFindingORM.id)
            )
        )
        .tuples()
        .all()
    )
    if len(rows) != len(wanted):
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Some claims were not found")

    incident = IncidentORM(
        id=uuid.uuid4(),
        organization_id=org_ctx.organization_id,
        brand_id=brand_id,
        title=payload.title,
        severity=max((f.severity or "LOW" for f, _ in rows), key=_RANK.__getitem__),
        status="open",
        created_at=datetime.now(tz=UTC),
    )
    db.add(incident)
    await db.flush()
    last: IncidentEventORM | None = None
    for finding, probe in rows:
        last = _next_event(
            incident.id,
            last,
            "evidence",
            {
                "claim_id": str(finding.id),
                "claim": finding.claim,
                "quote": finding.quote,
                "verdict": finding.verdict,
                "fact": finding.fact_statement,
                "confused_with": finding.confused_with,
                "verified_by": probe.verified_by,
                "reviewed_by_human": finding.human_is_false,
                "model": probe.model_name,
                "model_reported": probe.model_reported,
                "mode": probe.mode,
                "question": probe.probe_prompt,
                "answer": probe.llm_response,
                "citations": probe.citations or [],
                "observed_at": probe.probed_at.isoformat(),
            },
        )
        db.add(last)
    await db.commit()
    logger.info("Incident opened", incident_id=str(incident.id), claims=len(rows))
    return Incident.model_validate(incident)


@router.post("/{incident_id}/events", response_model=Incident, status_code=status.HTTP_201_CREATED)
async def add_event(
    brand_id: uuid.UUID,
    incident_id: uuid.UUID,
    payload: IncidentEventCreate,
    org_ctx: OrgContextDep,
    db: DbDep,
) -> Incident:
    """Add an entry, such as a notice sent to the provider. Entries cannot be edited."""
    incident = await _get_incident(db, org_ctx, brand_id, incident_id)
    events = await _events(db, incident_id)
    db.add(
        _next_event(
            incident_id,
            events[-1] if events else None,
            payload.event_type,
            {"text": payload.text, "recipient": payload.recipient, "by": org_ctx.user_id},
        )
    )
    incident.status = _STATUS_AFTER.get(payload.event_type, incident.status)
    try:
        await db.commit()
    except IntegrityError as exc:  # two entries at once would break the chain
        await db.rollback()
        raise HTTPException(
            status.HTTP_409_CONFLICT, "Another entry was added at the same time; try again"
        ) from exc
    return Incident.model_validate(incident)


@router.post("/{incident_id}/timestamp", response_model=Incident)
async def timestamp_incident(
    brand_id: uuid.UUID, incident_id: uuid.UUID, org_ctx: OrgContextDep, db: DbDep
) -> Incident:
    """Get an external timestamp for the file as it is now. Only its hash is sent."""
    tsa_url = get_settings().tsa_url
    if not tsa_url:
        raise HTTPException(status.HTTP_409_CONFLICT, "No timestamp authority is configured")
    incident = await _get_incident(db, org_ctx, brand_id, incident_id)
    last = (await _events(db, incident_id))[-1]
    try:
        token = await run_in_threadpool(request_timestamp, tsa_url, last.hash)
    except Exception as exc:
        logger.warning("Timestamp failed", error=type(exc).__name__)
        raise HTTPException(
            status.HTTP_502_BAD_GATEWAY, "The timestamp authority did not answer correctly"
        ) from exc
    db.add(
        _next_event(
            incident_id,
            last,
            "timestamp",
            {
                "authority": tsa_url,
                "sha256": last.hash,
                "covers_until_seq": last.seq,
                "response_base64": base64.b64encode(token).decode(),
            },
        )
    )
    await db.commit()
    return Incident.model_validate(incident)


@router.get("/{incident_id}/export")
async def export_incident(
    brand_id: uuid.UUID, incident_id: uuid.UUID, org_ctx: OrgContextDep, db: DbDep
) -> dict[str, Any]:
    """Full incident file with everything needed to check its integrity elsewhere."""
    brand = await _get_brand_or_404(brand_id, org_ctx, db)
    incident = await _get_incident(db, org_ctx, brand_id, incident_id)
    events = [
        {
            "seq": e.seq,
            "event_type": e.event_type,
            "created_at": e.created_at,
            "payload": e.payload,
            "prev_hash": e.prev_hash,
            "hash": e.hash,
        }
        for e in await _events(db, incident_id)
    ]
    return {
        "incident": Incident.model_validate(incident).model_dump(mode="json"),
        "brand": brand.name,
        "exported_at": datetime.now(tz=UTC).isoformat(),
        "integrity": {
            "chain_valid": verify_chain(events),
            "externally_timestamped": any(e["event_type"] == "timestamp" for e in events),
            "algorithm": (
                "hash = sha256(json([prev_hash, seq, event_type, created_at, payload])), "
                "sorted keys, no spaces, UTF-8; the first prev_hash is 64 zeros"
            ),
            "timestamp_check": (
                "openssl ts -verify -digest <sha256> -in <decoded response_base64> -CAfile <CA>"
            ),
        },
        "notice": (
            "Technical record of what AI systems answered. Each answer can vary between "
            "requests. This is not legal advice."
        ),
        "events": events,
    }
