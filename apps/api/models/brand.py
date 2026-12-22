"""Brand domain models (Pydantic v2) and ORM mapping."""

import hashlib
import uuid
from datetime import date, datetime
from typing import TYPE_CHECKING, Literal

from pydantic import BaseModel, Field, field_validator, model_validator
from sqlalchemy import DateTime, String
from sqlalchemy.dialects.postgresql import JSONB, UUID
from sqlalchemy.orm import Mapped, mapped_column, relationship
from sqlalchemy.sql import func

from apps.api.database import Base

if TYPE_CHECKING:
    from apps.api.models.competitor import CompetitorORM


# -----------------------------------------------------------------------
# ORM
# -----------------------------------------------------------------------
class BrandORM(Base):
    __tablename__ = "brands"

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    organization_id: Mapped[str] = mapped_column(String(128), nullable=False, index=True)
    name: Mapped[str] = mapped_column(String(256), nullable=False)
    slug: Mapped[str] = mapped_column(String(128), nullable=False, unique=True, index=True)
    manifest: Mapped[dict | None] = mapped_column(JSONB, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())

    competitors: Mapped[list["CompetitorORM"]] = relationship(  # type: ignore[name-defined]
        "CompetitorORM", back_populates="brand", cascade="all, delete-orphan"
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now()
    )


# -----------------------------------------------------------------------
# Pydantic v2 schemas
# -----------------------------------------------------------------------
FactKind = Literal["true", "false", "regulatory"]
Severity = Literal["LOW", "MEDIUM", "HIGH", "CRITICAL"]
_DEFAULT_SEVERITY: dict[str, Severity] = {
    "true": "MEDIUM",
    "false": "HIGH",
    "regulatory": "CRITICAL",
}


def _fact_id(kind: str, statement: str) -> str:
    """Stable ID, so findings keep pointing at the same fact when the manifest is re-saved."""
    return hashlib.sha256(f"{kind}:{statement.strip().lower()}".encode()).hexdigest()[:12]


class BrandFact(BaseModel):
    """One verifiable statement.

    kind: "true" = correct today; "false" = must not be stated; "regulatory" = a claim
    the brand is not allowed to make. severity = how bad it is when an AI gets it wrong.
    """

    id: str = Field(default="", max_length=64)
    statement: str = Field(min_length=1, max_length=500)
    kind: FactKind = "true"
    topic: str | None = Field(default=None, max_length=64)
    source_url: str | None = Field(default=None, max_length=2048, pattern=r"^https?://")
    valid_from: date | None = None
    valid_until: date | None = None
    severity: Severity | None = None

    @model_validator(mode="after")
    def _fill_defaults(self) -> "BrandFact":
        if self.valid_from and self.valid_until and self.valid_until < self.valid_from:
            raise ValueError("valid_until must not be earlier than valid_from")
        self.id = self.id or _fact_id(self.kind, self.statement)
        self.severity = self.severity or _DEFAULT_SEVERITY[self.kind]
        return self

    def is_expired(self, on: date) -> bool:
        return self.valid_until is not None and self.valid_until < on


class BrandManifest(BaseModel):
    """Ground truth for what a brand is — and is not.

    The plain string lists are kept for compatibility; ``facts`` carries the detail
    (source, validity dates, severity). ``all_facts`` merges both.
    """

    true_attributes: list[str] = Field(default_factory=list)
    false_attributes: list[str] = Field(default_factory=list)
    competitor_list: list[str] = Field(default_factory=list)
    regulatory_claims_to_avoid: list[str] = Field(default_factory=list)
    facts: list[BrandFact] = Field(default_factory=list, max_length=200)
    # What a customer would search for, e.g. "payroll software". Enables unbranded prompts.
    category: str | None = Field(default=None, max_length=128)
    languages: list[str] = Field(default_factory=lambda: ["en"], min_length=1, max_length=10)

    @field_validator("facts")
    @classmethod
    def _unique_ids(cls, facts: list[BrandFact]) -> list[BrandFact]:
        if len({f.id for f in facts}) != len(facts):
            raise ValueError("facts must be unique")
        return facts

    def all_facts(self, on: date | None = None) -> list[BrandFact]:
        """Structured facts plus the plain lists, without facts that are not valid yet."""
        on = on or date.today()
        merged = {f.id: f for f in self.facts if not (f.valid_from and f.valid_from > on)}
        known = {f.id for f in self.facts}
        legacy: list[tuple[FactKind, list[str]]] = [
            ("true", self.true_attributes),
            ("false", self.false_attributes),
            ("regulatory", self.regulatory_claims_to_avoid),
        ]
        for kind, statements in legacy:
            for statement in statements:
                if statement.strip() and _fact_id(kind, statement) not in known:
                    fact = BrandFact(statement=statement[:500], kind=kind)
                    merged.setdefault(fact.id, fact)
        return list(merged.values())


class BrandCreate(BaseModel):
    organization_id: str
    name: str = Field(min_length=1, max_length=256)
    slug: str = Field(min_length=1, max_length=128, pattern=r"^[a-z0-9-]+$")
    manifest: BrandManifest | None = None


class BrandUpdate(BaseModel):
    name: str | None = Field(default=None, max_length=256)
    manifest: BrandManifest | None = None


class Brand(BaseModel):
    model_config = {"from_attributes": True}

    id: uuid.UUID
    organization_id: str
    name: str
    slug: str
    manifest: BrandManifest | None = None
    created_at: datetime
    updated_at: datetime
