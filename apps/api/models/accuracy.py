"""ORM models and schemas for answer accuracy: claims, prompts, corrections, incidents."""

import uuid
from datetime import datetime
from typing import Any, Literal

from pydantic import BaseModel, Field
from sqlalchemy import (
    JSON,
    Boolean,
    DateTime,
    ForeignKey,
    Integer,
    SmallInteger,
    String,
    Text,
    UniqueConstraint,
)
from sqlalchemy.dialects.postgresql import UUID
from sqlalchemy.orm import Mapped, mapped_column
from sqlalchemy.sql import func

from apps.api.database import Base

Topic = Literal[
    "reliability",
    "innovation",
    "pricing_value",
    "market_leadership",
    "compliance",
    "support_quality",
]


class _BrandOwned:
    """Columns shared by every table that belongs to one brand of one tenant."""

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    organization_id: Mapped[str] = mapped_column(String(128), nullable=False, index=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )


def _brand_fk() -> Mapped[uuid.UUID]:
    return mapped_column(
        UUID(as_uuid=True), ForeignKey("brands.id", ondelete="CASCADE"), nullable=False, index=True
    )


class ClaimFindingORM(_BrandOwned, Base):
    """One claim taken from one AI answer, with its verdict and optional human review."""

    __tablename__ = "claim_findings"

    brand_id: Mapped[uuid.UUID] = _brand_fk()
    probe_result_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("probe_results.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    claim: Mapped[str] = mapped_column(Text, nullable=False)
    quote: Mapped[str] = mapped_column(Text, nullable=False)
    topic: Mapped[str | None] = mapped_column(String(64))
    stance: Mapped[int] = mapped_column(SmallInteger, nullable=False, default=0)
    verdict: Mapped[str] = mapped_column(String(16), nullable=False)
    severity: Mapped[str | None] = mapped_column(String(16))
    fact_id: Mapped[str | None] = mapped_column(String(64), index=True)
    fact_statement: Mapped[str | None] = mapped_column(Text)
    confused_with: Mapped[str | None] = mapped_column(String(256))
    # Human review. `sampled` marks claims handed out at random by the review queue: only
    # those are used to calibrate, because hand-picked claims are not representative.
    sampled: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    human_is_false: Mapped[bool | None] = mapped_column(Boolean)
    reviewed_by: Mapped[str | None] = mapped_column(String(128))
    reviewed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class CustomPromptORM(_BrandOwned, Base):
    """A question the customer wants asked in every scan."""

    __tablename__ = "custom_prompts"

    brand_id: Mapped[uuid.UUID] = _brand_fk()
    text: Mapped[str] = mapped_column(Text, nullable=False)
    language: Mapped[str] = mapped_column(String(8), nullable=False, default="en")
    topic: Mapped[str | None] = mapped_column(String(64))
    is_active: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)


class CorrectionORM(_BrandOwned, Base):
    """Something the customer did to fix a wrong fact, so its effect can be measured."""

    __tablename__ = "corrections"

    brand_id: Mapped[uuid.UUID] = _brand_fk()
    fact_id: Mapped[str] = mapped_column(String(64), nullable=False)
    fact_statement: Mapped[str] = mapped_column(Text, nullable=False)
    description: Mapped[str] = mapped_column(Text, nullable=False)
    url: Mapped[str | None] = mapped_column(String(2048))
    applied_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)


class IncidentORM(_BrandOwned, Base):
    """A case file about a wrong AI statement."""

    __tablename__ = "incidents"

    brand_id: Mapped[uuid.UUID] = _brand_fk()
    title: Mapped[str] = mapped_column(String(256), nullable=False)
    severity: Mapped[str] = mapped_column(String(16), nullable=False)
    status: Mapped[str] = mapped_column(String(16), nullable=False, default="open")


class IncidentEventORM(Base):
    """Append-only, hash-chained entry in an incident file."""

    __tablename__ = "incident_events"
    __table_args__ = (UniqueConstraint("incident_id", "seq", name="uq_incident_events_seq"),)

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    incident_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("incidents.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    seq: Mapped[int] = mapped_column(Integer, nullable=False)
    event_type: Mapped[str] = mapped_column(String(32), nullable=False)
    payload: Mapped[dict[str, Any]] = mapped_column(JSON, nullable=False)
    # Stored as the exact text that was hashed, so a database round trip cannot change it.
    created_at: Mapped[str] = mapped_column(String(40), nullable=False)
    prev_hash: Mapped[str] = mapped_column(String(64), nullable=False)
    hash: Mapped[str] = mapped_column(String(64), nullable=False)


class SourceCheckORM(_BrandOwned, Base):
    """A web page checked against the brand's facts and for text aimed at AI models."""

    __tablename__ = "source_checks"

    brand_id: Mapped[uuid.UUID] = _brand_fk()
    url: Mapped[str] = mapped_column(String(2048), nullable=False)
    final_url: Mapped[str] = mapped_column(String(2048), nullable=False)
    content_sha256: Mapped[str] = mapped_column(String(64), nullable=False)
    fact_findings: Mapped[list[dict[str, Any]]] = mapped_column(JSON, nullable=False)
    safety_findings: Mapped[list[dict[str, Any]]] = mapped_column(JSON, nullable=False)
    method: Mapped[str] = mapped_column(String(64), nullable=False)


# ---------------------------------------------------------------------------
# Pydantic schemas
# ---------------------------------------------------------------------------


class ClaimFinding(BaseModel):
    model_config = {"from_attributes": True}

    id: uuid.UUID
    probe_result_id: uuid.UUID
    claim: str
    quote: str
    topic: str | None
    stance: int
    verdict: str
    severity: str | None
    fact_id: str | None
    fact_statement: str | None
    confused_with: str | None
    human_is_false: bool | None
    created_at: datetime


class ClaimWithContext(ClaimFinding):
    model_name: str
    mode: str
    probe_prompt: str
    citations: list[dict[str, str]]


class CustomPromptCreate(BaseModel):
    text: str = Field(min_length=5, max_length=1000)
    language: str = Field(default="en", pattern=r"^[a-z]{2}(-[A-Z]{2})?$")
    topic: Topic | None = None


class CustomPrompt(CustomPromptCreate):
    model_config = {"from_attributes": True}

    id: uuid.UUID
    is_active: bool
    created_at: datetime


class CorrectionCreate(BaseModel):
    fact_id: str = Field(max_length=64)
    description: str = Field(min_length=3, max_length=2000)
    url: str | None = Field(default=None, max_length=2048, pattern=r"^https?://")
    applied_at: datetime | None = None


class Correction(BaseModel):
    model_config = {"from_attributes": True}

    id: uuid.UUID
    fact_id: str
    fact_statement: str
    description: str
    url: str | None
    applied_at: datetime
    created_at: datetime


class IncidentCreate(BaseModel):
    finding_ids: list[uuid.UUID] = Field(min_length=1, max_length=50)
    title: str = Field(min_length=3, max_length=256)


class IncidentEventCreate(BaseModel):
    """`notice` = the provider was told; the rest are internal progress."""

    event_type: Literal["notice", "vendor_reply", "note", "resolved", "reopened"]
    text: str = Field(min_length=1, max_length=5000)
    recipient: str | None = Field(default=None, max_length=256)


class Incident(BaseModel):
    model_config = {"from_attributes": True}

    id: uuid.UUID
    title: str
    severity: str
    status: str
    created_at: datetime


class SourceCheckCreate(BaseModel):
    url: str = Field(max_length=2048, pattern=r"^https?://")


class SourceCheck(BaseModel):
    model_config = {"from_attributes": True}

    id: uuid.UUID
    url: str
    final_url: str
    fact_findings: list[dict[str, Any]]
    safety_findings: list[dict[str, Any]]
    method: str
    created_at: datetime
