"""Answer accuracy: claim findings, prompts, corrections, incidents, source checks.

Also separates competitor SPS rows from the brand's own. Until now they were stored under
the monitored brand and only told apart by a ":competitor:<id>" tag in dag_run_id.

Revision ID: 010
Revises: 009
"""

from __future__ import annotations

from typing import Any

import sqlalchemy as sa
from alembic import op

revision = "010"
down_revision = "009"
branch_labels = None
depends_on = None

_UUID_RE = "[0-9a-fA-F]{8}(-[0-9a-fA-F]{4}){3}-[0-9a-fA-F]{12}"


def _id() -> sa.Column[Any]:
    return sa.Column(
        "id", sa.UUID(as_uuid=True), primary_key=True, server_default=sa.text("gen_random_uuid()")
    )


def _owned() -> list[sa.Column[Any]]:
    return [
        _id(),
        sa.Column("organization_id", sa.String(128), nullable=False),
        sa.Column(
            "brand_id",
            sa.UUID(as_uuid=True),
            sa.ForeignKey("brands.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column(
            "created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()
        ),
    ]


_OWNED_TABLES = ("claim_findings", "custom_prompts", "corrections", "incidents", "source_checks")


def upgrade() -> None:
    op.add_column("probe_results", sa.Column("scan_job_id", sa.UUID(as_uuid=True), nullable=True))
    op.add_column("probe_results", sa.Column("prompt_key", sa.String(128), nullable=True))
    op.add_column(
        "probe_results", sa.Column("mode", sa.String(16), nullable=False, server_default="api")
    )
    op.add_column(
        "probe_results", sa.Column("language", sa.String(8), nullable=False, server_default="en")
    )
    op.add_column(
        "probe_results",
        sa.Column("is_control", sa.Boolean, nullable=False, server_default=sa.false()),
    )
    op.add_column("probe_results", sa.Column("citations", sa.JSON, nullable=True))
    op.add_column("probe_results", sa.Column("model_reported", sa.String(128), nullable=True))
    op.add_column("probe_results", sa.Column("verified_by", sa.String(64), nullable=True))
    op.create_index("ix_probe_results_scan_job_id", "probe_results", ["scan_job_id"])

    op.add_column("sps_scores", sa.Column("competitor_id", sa.UUID(as_uuid=True), nullable=True))
    op.create_index("ix_sps_scores_competitor_id", "sps_scores", ["competitor_id"])
    op.execute(
        "UPDATE sps_scores SET competitor_id = split_part(dag_run_id, ':competitor:', 2)::uuid "
        f"WHERE dag_run_id ~ ':competitor:{_UUID_RE}$'"
    )
    # Tagged rows without a usable competitor cannot be attributed to anyone.
    op.execute(
        "DELETE FROM sps_scores WHERE competitor_id IS NULL AND dag_run_id LIKE '%:competitor:%'"
    )

    op.create_table(
        "claim_findings",
        *_owned(),
        sa.Column(
            "probe_result_id",
            sa.UUID(as_uuid=True),
            sa.ForeignKey("probe_results.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("claim", sa.Text, nullable=False),
        sa.Column("quote", sa.Text, nullable=False),
        sa.Column("topic", sa.String(64), nullable=True),
        sa.Column("stance", sa.SmallInteger, nullable=False, server_default="0"),
        sa.Column("verdict", sa.String(16), nullable=False),
        sa.Column("severity", sa.String(16), nullable=True),
        sa.Column("fact_id", sa.String(64), nullable=True),
        sa.Column("fact_statement", sa.Text, nullable=True),
        sa.Column("confused_with", sa.String(256), nullable=True),
        sa.Column("sampled", sa.Boolean, nullable=False, server_default=sa.false()),
        sa.Column("human_is_false", sa.Boolean, nullable=True),
        sa.Column("reviewed_by", sa.String(128), nullable=True),
        sa.Column("reviewed_at", sa.DateTime(timezone=True), nullable=True),
    )
    op.create_index("ix_claim_findings_probe_result_id", "claim_findings", ["probe_result_id"])
    op.create_index("ix_claim_findings_fact_id", "claim_findings", ["fact_id"])

    op.create_table(
        "custom_prompts",
        *_owned(),
        sa.Column("text", sa.Text, nullable=False),
        sa.Column("language", sa.String(8), nullable=False, server_default="en"),
        sa.Column("topic", sa.String(64), nullable=True),
        sa.Column("is_active", sa.Boolean, nullable=False, server_default=sa.true()),
    )
    op.create_table(
        "corrections",
        *_owned(),
        sa.Column("fact_id", sa.String(64), nullable=False),
        sa.Column("fact_statement", sa.Text, nullable=False),
        sa.Column("description", sa.Text, nullable=False),
        sa.Column("url", sa.String(2048), nullable=True),
        sa.Column("applied_at", sa.DateTime(timezone=True), nullable=False),
    )
    op.create_table(
        "incidents",
        *_owned(),
        sa.Column("title", sa.String(256), nullable=False),
        sa.Column("severity", sa.String(16), nullable=False),
        sa.Column("status", sa.String(16), nullable=False, server_default="open"),
    )
    op.create_table(
        "incident_events",
        _id(),
        sa.Column(
            "incident_id",
            sa.UUID(as_uuid=True),
            sa.ForeignKey("incidents.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("seq", sa.Integer, nullable=False),
        sa.Column("event_type", sa.String(32), nullable=False),
        sa.Column("payload", sa.JSON, nullable=False),
        sa.Column("created_at", sa.String(40), nullable=False),
        sa.Column("prev_hash", sa.String(64), nullable=False),
        sa.Column("hash", sa.String(64), nullable=False),
        sa.UniqueConstraint("incident_id", "seq", name="uq_incident_events_seq"),
    )
    op.create_index("ix_incident_events_incident_id", "incident_events", ["incident_id"])
    op.create_table(
        "source_checks",
        *_owned(),
        sa.Column("url", sa.String(2048), nullable=False),
        sa.Column("final_url", sa.String(2048), nullable=False),
        sa.Column("content_sha256", sa.String(64), nullable=False),
        sa.Column("fact_findings", sa.JSON, nullable=False),
        sa.Column("safety_findings", sa.JSON, nullable=False),
        sa.Column("method", sa.String(64), nullable=False),
    )
    for table in _OWNED_TABLES:
        op.create_index(f"ix_{table}_brand_id", table, ["brand_id"])
        op.create_index(f"ix_{table}_organization_id", table, ["organization_id"])


def downgrade() -> None:
    op.drop_table("incident_events")
    for table in _OWNED_TABLES:
        op.drop_table(table)
    op.drop_index("ix_sps_scores_competitor_id", table_name="sps_scores")
    op.drop_column("sps_scores", "competitor_id")
    op.drop_index("ix_probe_results_scan_job_id", table_name="probe_results")
    for column in (
        "verified_by",
        "model_reported",
        "citations",
        "is_control",
        "language",
        "mode",
        "prompt_key",
        "scan_job_id",
    ):
        op.drop_column("probe_results", column)
