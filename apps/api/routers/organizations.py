"""Organizations router — GDPR data deletion (cascade all org data)."""

from __future__ import annotations

import uuid
from typing import Annotated

import structlog
from fastapi import APIRouter, Depends, HTTPException, status
from fastapi.responses import Response
from sqlalchemy import delete, select, text
from sqlalchemy.ext.asyncio import AsyncSession

from apps.api.auth.api_keys import require_role
from apps.api.auth.context import OrgContextDep
from apps.api.database import get_db
from apps.api.models.accuracy import (
    ClaimFindingORM,
    CorrectionORM,
    CustomPromptORM,
    IncidentEventORM,
    IncidentORM,
    SourceCheckORM,
)
from apps.api.models.api_key import ApiKeyORM
from apps.api.models.brand import BrandORM
from apps.api.models.db import AlertORM
from apps.api.models.embedding_cost import EmbeddingCostORM
from apps.api.models.infra_cost import InfraCostORM
from apps.api.models.onboarding import (
    FeatureFlagORM,
    NpsResponseORM,
    OnboardingStateORM,
    OrganizationORM,
)
from apps.api.models.probe_result import ProbeResultORM
from apps.api.models.report import AlertNotificationORM, AlertRuleORM, ReportORM
from apps.api.models.scan_job import ScanJobORM
from apps.api.models.sps_score import SPSScoreORM
from apps.api.models.webhook import WebhookEndpointORM
from ml.embeddings.qdrant_store import BRAND_EMBEDDINGS, COMPETITOR_EMBEDDINGS

logger = structlog.get_logger(__name__)

router = APIRouter(prefix="/api/v1/organizations", tags=["organizations"])

DbDep = Annotated[AsyncSession, Depends(get_db)]


# ---------------------------------------------------------------------------
# DELETE /api/v1/organizations/{org_id} — GDPR right to erasure
# ---------------------------------------------------------------------------


@router.delete(
    "/{org_id}",
    dependencies=[require_role("admin")],
    summary="GDPR data deletion — cascades all organization data",
)
async def delete_organization(
    org_id: str,
    org_ctx: OrgContextDep,
    db: DbDep,
) -> Response:
    """Permanently delete all data for an organization.

    Enforces org isolation: callers can only delete their own organization.
    Cascades: brands, scan jobs, reports, alert rules, costs, API keys, NPS responses.
    Qdrant and Neo4j vectors are best-effort deleted (failures are logged, not re-raised).
    """
    # Org isolation — a caller can only delete their own org
    if org_ctx.organization_id != org_id:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="You can only delete your own organization.",
        )

    org_result = await db.execute(select(OrganizationORM).where(OrganizationORM.slug == org_id))
    org = org_result.scalar_one_or_none()
    if org is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Organization not found.")

    logger.warning("GDPR deletion initiated", org_id=org_id)

    # 1. Collect brand IDs first (needed for cascading scan-job deletes)
    brand_ids_result = await db.execute(
        select(BrandORM.id).where(BrandORM.organization_id == org_id)
    )
    brand_ids = list(brand_ids_result.scalars().all())

    # 2. Delete scan jobs for all org brands
    if brand_ids:
        await db.execute(delete(ScanJobORM).where(ScanJobORM.brand_id.in_(brand_ids)))

    # 3. Delete notifications (they reference alerts), alerts, rules, webhooks and reports
    await db.execute(
        delete(AlertNotificationORM).where(
            AlertNotificationORM.alert_id.in_(
                select(AlertORM.id).where(AlertORM.organization_id == org_id)
            )
        )
    )
    await db.execute(delete(AlertORM).where(AlertORM.organization_id == org_id))
    await db.execute(delete(AlertRuleORM).where(AlertRuleORM.organization_id == org_id))
    await db.execute(delete(WebhookEndpointORM).where(WebhookEndpointORM.organization_id == org_id))
    await db.execute(delete(FeatureFlagORM).where(FeatureFlagORM.organization_id == org_id))
    if brand_ids:
        await db.execute(delete(ReportORM).where(ReportORM.brand_id.in_(brand_ids)))
        await db.execute(delete(SPSScoreORM).where(SPSScoreORM.brand_id.in_(brand_ids)))

    # Answer accuracy data, children first
    await db.execute(
        delete(IncidentEventORM).where(
            IncidentEventORM.incident_id.in_(
                select(IncidentORM.id).where(IncidentORM.organization_id == org_id)
            )
        )
    )
    for table in (
        IncidentORM,
        ClaimFindingORM,
        CorrectionORM,
        CustomPromptORM,
        SourceCheckORM,
        ProbeResultORM,
    ):
        await db.execute(delete(table).where(table.organization_id == org_id))
    # brand_mentions has no ORM model
    await db.execute(
        text("DELETE FROM brand_mentions WHERE organization_id = :org_id"), {"org_id": org_id}
    )

    # 4. Delete brands
    await db.execute(delete(BrandORM).where(BrandORM.organization_id == org_id))

    # 5. Cost records
    await db.execute(delete(EmbeddingCostORM).where(EmbeddingCostORM.org_id == org_id))
    await db.execute(delete(InfraCostORM).where(InfraCostORM.organization_id == org_id))

    # 6. Onboarding + NPS
    await db.execute(delete(OnboardingStateORM).where(OnboardingStateORM.organization_id == org_id))
    await db.execute(delete(NpsResponseORM).where(NpsResponseORM.organization_id == org_id))

    # 7. API keys
    await db.execute(delete(ApiKeyORM).where(ApiKeyORM.organization_id == org_id))

    # 8. Organization record itself
    await db.execute(delete(OrganizationORM).where(OrganizationORM.slug == org_id))

    await db.commit()

    logger.warning(
        "GDPR deletion complete — all org data permanently removed",
        org_id=org_id,
        brand_count=len(brand_ids),
    )

    # Best effort: a failure here is logged, the relational data is already gone
    await _delete_vector_data(org_id, brand_ids)
    return Response(status_code=status.HTTP_204_NO_CONTENT)


async def _delete_vector_data(org_id: str, brand_ids: list[uuid.UUID]) -> None:
    """Best-effort deletion of Qdrant points and Neo4j nodes for an org."""
    try:
        from qdrant_client import AsyncQdrantClient

        from apps.api.config import get_settings

        settings = get_settings()
        qc = AsyncQdrantClient(url=settings.qdrant_url, api_key=settings.qdrant_api_key or None)
        from qdrant_client.models import FieldCondition, Filter, MatchValue

        for collection in (BRAND_EMBEDDINGS, COMPETITOR_EMBEDDINGS):
            for brand_id in brand_ids:
                await qc.delete(
                    collection_name=collection,
                    points_selector=Filter(
                        must=[FieldCondition(key="brand_id", match=MatchValue(value=str(brand_id)))]
                    ),
                )
        logger.info("Qdrant vectors deleted", org_id=org_id, brand_count=len(brand_ids))
    except Exception as exc:  # noqa: BLE001
        logger.warning("Qdrant deletion failed (best-effort)", org_id=org_id, error=str(exc))

    try:
        from neo4j import AsyncGraphDatabase

        from apps.api.config import get_settings

        settings = get_settings()
        async with (
            AsyncGraphDatabase.driver(
                settings.neo4j_uri,
                auth=(settings.neo4j_user, settings.neo4j_password),
            ) as driver,
            driver.session() as session,
        ):
            await session.run(
                "MATCH (b:Brand {organization_id: $org_id}) DETACH DELETE b",
                org_id=org_id,
            )
        logger.info("Neo4j nodes deleted", org_id=org_id)
    except Exception as exc:  # noqa: BLE001
        logger.warning("Neo4j deletion failed (best-effort)", org_id=org_id, error=str(exc))
