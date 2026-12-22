"""Answer accuracy: metrics, claims, human review, questions, corrections, source checks."""

from __future__ import annotations

import hashlib
import uuid
from datetime import UTC, datetime, timedelta
from typing import Annotated, Any

import structlog
from fastapi import APIRouter, Depends, HTTPException, Query, Response, status
from fastapi.concurrency import run_in_threadpool
from pydantic import BaseModel
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from apps.api.auth.context import OrgContextDep
from apps.api.config import get_settings
from apps.api.database import get_db
from apps.api.models.accuracy import (
    ClaimFinding,
    ClaimFindingORM,
    ClaimWithContext,
    Correction,
    CorrectionCreate,
    CorrectionORM,
    CustomPrompt,
    CustomPromptCreate,
    CustomPromptORM,
    SourceCheck,
    SourceCheckCreate,
    SourceCheckORM,
)
from apps.api.models.brand import BrandManifest
from apps.api.models.probe_result import ProbeResultORM
from apps.api.routers.brands import _get_brand_or_404
from apps.api.services import accuracy
from ml.hallucination.claims import ERROR_VERDICTS, Verification, verify_answer
from ml.llm.client import LLMClient
from ml.safety.fetcher import FetchError, Page, fetch_page
from ml.safety.scanner import SafetyFinding, extract_text, scan_page

logger = structlog.get_logger(__name__)

router = APIRouter(prefix="/api/v1/brands/{brand_id}", tags=["accuracy"])

DbDep = Annotated[AsyncSession, Depends(get_db)]
_MAX_CUSTOM_PROMPTS = 20


async def _load_answers(
    db: AsyncSession, org_id: str, brand_id: uuid.UUID, days: int
) -> list[accuracy.Answer]:
    since = datetime.now(tz=UTC) - timedelta(days=days)
    return accuracy.group_answers(
        (await db.execute(accuracy.answers_query(org_id, brand_id, since))).all()
    )


async def _label_counts(db: AsyncSession, brand_id: uuid.UUID, model: str) -> accuracy.LabelCounts:
    f = ClaimFindingORM
    flagged = f.verdict.in_(ERROR_VERDICTS)
    rows = await db.execute(
        select(flagged, f.human_is_false, func.count())
        .join(ProbeResultORM, ProbeResultORM.id == f.probe_result_id)
        .where(
            f.brand_id == brand_id,
            f.sampled.is_(True),
            f.human_is_false.is_not(None),
            ProbeResultORM.model_name == model,
            ProbeResultORM.is_control.is_(False),
        )
        .group_by(flagged, f.human_is_false)
    )
    counts = {(bool(a), bool(b)): n for a, b, n in rows}
    return accuracy.LabelCounts(
        flagged_false=counts.get((True, True), 0),
        flagged=counts.get((True, True), 0) + counts.get((True, False), 0),
        unflagged_false=counts.get((False, True), 0),
        unflagged=counts.get((False, True), 0) + counts.get((False, False), 0),
    )


# ---------------------------------------------------------------------------
# Metrics
# ---------------------------------------------------------------------------


@router.get("/accuracy")
async def get_accuracy(
    brand_id: uuid.UUID,
    org_ctx: OrgContextDep,
    db: DbDep,
    days: int = Query(default=28, ge=1, le=365),
) -> dict[str, Any]:
    """Share of AI answers with a wrong claim, with 95% intervals.

    `null` means there are no verified answers yet; it is never reported as zero.
    """
    await _get_brand_or_404(brand_id, org_ctx, db)
    answers = await _load_answers(db, org_ctx.organization_id, brand_id, days)
    brand_answers = [a for a in answers if not a.is_control]
    overall = accuracy.error_rate(brand_answers)
    control = accuracy.error_rate(a for a in answers if a.is_control)

    models = []
    for model, mode in sorted({(a.model, a.mode) for a in brand_answers}):
        mine = [a for a in brand_answers if (a.model, a.mode) == (model, mode)]
        rate = accuracy.error_rate(mine)
        assert rate is not None  # `mine` is never empty here
        models.append(
            {
                "model": model,
                "mode": mode,
                "error_rate": rate.to_dict(),
                "claims": accuracy.claim_accuracy(mine, await _label_counts(db, brand_id, model)),
            }
        )
    return {
        "days": days,
        "answers": len(brand_answers),
        "error_rate": overall.to_dict() if overall else None,
        "control_error_rate": control.to_dict() if control else None,
        "models": models,
        "perception": accuracy.perception(brand_answers),
        "diagnosis": accuracy.diagnose(brand_answers),
        "weekly_changes": accuracy.changes(answers),
    }


# ---------------------------------------------------------------------------
# Claims and human review
# ---------------------------------------------------------------------------


def _claims_query(brand_id: uuid.UUID, org_id: str) -> Any:
    return (
        select(ClaimFindingORM, ProbeResultORM)
        .join(ProbeResultORM, ProbeResultORM.id == ClaimFindingORM.probe_result_id)
        .where(
            ClaimFindingORM.brand_id == brand_id,
            ClaimFindingORM.organization_id == org_id,
            ProbeResultORM.is_control.is_(False),
        )
    )


def _with_context(finding: ClaimFindingORM, probe: ProbeResultORM) -> ClaimWithContext:
    return ClaimWithContext(
        **ClaimFinding.model_validate(finding).model_dump(),
        model_name=probe.model_name,
        mode=probe.mode,
        probe_prompt=probe.probe_prompt,
        citations=probe.citations or [],
    )


@router.get("/claims", response_model=list[ClaimWithContext])
async def list_claims(
    brand_id: uuid.UUID,
    org_ctx: OrgContextDep,
    db: DbDep,
    verdict: Annotated[list[str], Query()] = list(ERROR_VERDICTS),  # noqa: B006, B008
    limit: int = Query(default=50, ge=1, le=200),
) -> list[ClaimWithContext]:
    """Claims from AI answers, newest first. Defaults to the wrong ones."""
    await _get_brand_or_404(brand_id, org_ctx, db)
    rows = await db.execute(
        _claims_query(brand_id, org_ctx.organization_id)
        .where(ClaimFindingORM.verdict.in_(verdict))
        .order_by(ClaimFindingORM.created_at.desc())
        .limit(limit)
    )
    return [_with_context(f, p) for f, p in rows]


@router.post("/claims/review-queue", response_model=list[ClaimWithContext])
async def draw_review_queue(
    brand_id: uuid.UUID,
    org_ctx: OrgContextDep,
    db: DbDep,
    size: int = Query(default=10, ge=2, le=50),
) -> list[ClaimWithContext]:
    """Draw random claims to review, half flagged as wrong and half not.

    Both halves are needed: the first measures false alarms, the second missed errors.
    Claims drawn before and not reviewed yet are returned first.
    """
    await _get_brand_or_404(brand_id, org_ctx, db)
    picked: list[ClaimWithContext] = []
    flagged = ClaimFindingORM.verdict.in_(ERROR_VERDICTS)
    for group in (flagged, ~flagged):
        rows = await db.execute(
            _claims_query(brand_id, org_ctx.organization_id)
            .where(group, ClaimFindingORM.human_is_false.is_(None))
            .order_by(ClaimFindingORM.sampled.desc(), func.random())
            .limit(size // 2)
        )
        for finding, probe in rows:
            finding.sampled = True
            picked.append(_with_context(finding, probe))
    await db.commit()
    return picked


class ReviewRequest(BaseModel):
    is_false: bool


@router.put("/claims/{claim_id}/review", response_model=ClaimFinding)
async def review_claim(
    brand_id: uuid.UUID,
    claim_id: uuid.UUID,
    payload: ReviewRequest,
    org_ctx: OrgContextDep,
    db: DbDep,
) -> ClaimFinding:
    """Record whether a person considers the claim false."""
    await _get_brand_or_404(brand_id, org_ctx, db)
    finding = await db.scalar(
        select(ClaimFindingORM).where(
            ClaimFindingORM.id == claim_id,
            ClaimFindingORM.brand_id == brand_id,
            ClaimFindingORM.organization_id == org_ctx.organization_id,
        )
    )
    if finding is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Claim not found")
    finding.human_is_false = payload.is_false
    finding.reviewed_by = str(org_ctx.user_id or "api-key")[:128]
    finding.reviewed_at = datetime.now(tz=UTC)
    await db.commit()
    return ClaimFinding.model_validate(finding)


# ---------------------------------------------------------------------------
# Custom questions
# ---------------------------------------------------------------------------


@router.get("/prompts", response_model=list[CustomPrompt])
async def list_prompts(
    brand_id: uuid.UUID, org_ctx: OrgContextDep, db: DbDep
) -> list[CustomPrompt]:
    await _get_brand_or_404(brand_id, org_ctx, db)
    rows = await db.scalars(
        select(CustomPromptORM)
        .where(CustomPromptORM.brand_id == brand_id, CustomPromptORM.is_active.is_(True))
        .order_by(CustomPromptORM.created_at)
    )
    return [CustomPrompt.model_validate(p) for p in rows]


@router.post("/prompts", response_model=CustomPrompt, status_code=status.HTTP_201_CREATED)
async def create_prompt(
    brand_id: uuid.UUID, payload: CustomPromptCreate, org_ctx: OrgContextDep, db: DbDep
) -> CustomPrompt:
    """Add a question to every scan. `{brand}` is replaced with the brand name."""
    if len(await list_prompts(brand_id, org_ctx, db)) >= _MAX_CUSTOM_PROMPTS:
        raise HTTPException(
            status.HTTP_409_CONFLICT, f"A brand can have {_MAX_CUSTOM_PROMPTS} custom questions"
        )
    prompt = CustomPromptORM(
        id=uuid.uuid4(),
        organization_id=org_ctx.organization_id,
        brand_id=brand_id,
        **payload.model_dump(),
        is_active=True,
        created_at=datetime.now(tz=UTC),
    )
    db.add(prompt)
    await db.commit()
    return CustomPrompt.model_validate(prompt)


@router.delete("/prompts/{prompt_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_prompt(
    brand_id: uuid.UUID, prompt_id: uuid.UUID, org_ctx: OrgContextDep, db: DbDep
) -> Response:
    """Stop asking a question. Past answers are kept."""
    await _get_brand_or_404(brand_id, org_ctx, db)
    prompt = await db.scalar(
        select(CustomPromptORM).where(
            CustomPromptORM.id == prompt_id, CustomPromptORM.brand_id == brand_id
        )
    )
    if prompt is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Question not found")
    prompt.is_active = False
    await db.commit()
    return Response(status_code=status.HTTP_204_NO_CONTENT)


# ---------------------------------------------------------------------------
# Corrections
# ---------------------------------------------------------------------------


class CorrectionWithEffect(Correction):
    effect: dict[str, Any]


@router.post("/corrections", response_model=Correction, status_code=status.HTTP_201_CREATED)
async def create_correction(
    brand_id: uuid.UUID, payload: CorrectionCreate, org_ctx: OrgContextDep, db: DbDep
) -> Correction:
    """Record an action taken to fix a wrong fact, to measure its effect later."""
    brand = await _get_brand_or_404(brand_id, org_ctx, db)
    facts = {f.id: f for f in BrandManifest(**(brand.manifest or {})).all_facts()}
    if payload.fact_id not in facts:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Fact not found in the brand manifest")
    now = datetime.now(tz=UTC)
    applied_at = payload.applied_at or now
    if applied_at.tzinfo is None:
        applied_at = applied_at.replace(tzinfo=UTC)
    if applied_at > now:
        raise HTTPException(
            status.HTTP_422_UNPROCESSABLE_ENTITY, "applied_at must not be in the future"
        )
    correction = CorrectionORM(
        id=uuid.uuid4(),
        organization_id=org_ctx.organization_id,
        brand_id=brand_id,
        fact_id=payload.fact_id,
        fact_statement=facts[payload.fact_id].statement,
        description=payload.description,
        url=payload.url,
        applied_at=applied_at,
        created_at=now,
    )
    db.add(correction)
    await db.commit()
    return Correction.model_validate(correction)


@router.get("/corrections", response_model=list[CorrectionWithEffect])
async def list_corrections(
    brand_id: uuid.UUID, org_ctx: OrgContextDep, db: DbDep
) -> list[CorrectionWithEffect]:
    """Corrections with their measured effect, which can be "no measurable effect"."""
    await _get_brand_or_404(brand_id, org_ctx, db)
    corrections = (
        await db.scalars(
            select(CorrectionORM)
            .where(CorrectionORM.brand_id == brand_id)
            .order_by(CorrectionORM.applied_at.desc())
        )
    ).all()
    if not corrections:
        return []
    answers = await _load_answers(db, org_ctx.organization_id, brand_id, days=365)
    return [
        CorrectionWithEffect(
            **Correction.model_validate(c).model_dump(),
            effect=accuracy.correction_effect(answers, c.fact_id, c.applied_at),
        )
        for c in corrections
    ]


# ---------------------------------------------------------------------------
# Source checks
# ---------------------------------------------------------------------------


def _check_page(
    url: str, brand_name: str, manifest: BrandManifest
) -> tuple[Page, Verification, list[SafetyFinding]]:
    settings = get_settings()
    page = fetch_page(url)
    visible, _ = extract_text(page.text)
    client = LLMClient(
        openai_api_key=settings.openai_api_key,
        gemini_api_key=settings.gemini_api_key,
        anthropic_api_key=settings.anthropic_api_key,
    )
    verification = verify_answer(
        visible[:24_000],
        subject=brand_name,
        facts=manifest.all_facts(),
        competitors=manifest.competitor_list,
        client=client,
        judge_model=settings.judge_model,
    )
    return page, verification, scan_page(page.text)


@router.post("/source-checks", response_model=SourceCheck, status_code=status.HTTP_201_CREATED)
async def create_source_check(
    brand_id: uuid.UUID, payload: SourceCheckCreate, org_ctx: OrgContextDep, db: DbDep
) -> SourceCheck:
    """Fetch a page, usually one an AI cited, and check it.

    Reports which brand facts the page gets wrong, and text that seems written to steer AI
    models. The latter is a lead to investigate, not proof of intent.
    """
    brand = await _get_brand_or_404(brand_id, org_ctx, db)
    manifest = BrandManifest(**(brand.manifest or {}))
    try:
        page, verification, safety = await run_in_threadpool(
            _check_page, payload.url, brand.name, manifest
        )
    except FetchError as exc:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_ENTITY, str(exc)) from exc
    if page.status >= 400:
        raise HTTPException(
            status.HTTP_422_UNPROCESSABLE_ENTITY, f"The page answered with HTTP {page.status}"
        )
    check = SourceCheckORM(
        id=uuid.uuid4(),
        organization_id=org_ctx.organization_id,
        brand_id=brand_id,
        url=payload.url,
        final_url=page.url[:2048],
        content_sha256=hashlib.sha256(page.text.encode()).hexdigest(),
        fact_findings=[
            {
                "claim": f.claim,
                "quote": f.quote,
                "verdict": f.verdict,
                "severity": f.severity,
                "fact_id": f.fact_id,
                "fact_statement": f.fact_statement,
                "confused_with": f.confused_with,
            }
            for f in verification.findings
            if f.verdict != "unverified"
        ],
        safety_findings=[f.to_dict() for f in safety],
        method=verification.method[:64],
        created_at=datetime.now(tz=UTC),
    )
    db.add(check)
    await db.commit()
    logger.info("Source checked", brand_id=str(brand_id), check_id=str(check.id))
    return SourceCheck.model_validate(check)


@router.get("/source-checks", response_model=list[SourceCheck])
async def list_source_checks(
    brand_id: uuid.UUID, org_ctx: OrgContextDep, db: DbDep
) -> list[SourceCheck]:
    await _get_brand_or_404(brand_id, org_ctx, db)
    rows = await db.scalars(
        select(SourceCheckORM)
        .where(SourceCheckORM.brand_id == brand_id)
        .order_by(SourceCheckORM.created_at.desc())
        .limit(50)
    )
    return [SourceCheck.model_validate(c) for c in rows]
