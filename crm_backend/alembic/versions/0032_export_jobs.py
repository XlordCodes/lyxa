"""exports that are built in the background, and fetched when they are ready

Revision ID: 0032_export_jobs
Revises: 0031_activity_feed_index
Create Date: 2026-12-13

A row per export someone asked for, with the file it produced. Tenant-scoped
like every other table, with ENABLE and FORCE, because the app role owns the
tables and the policy has to apply to it too.

Two indexes, both for queries that already exist: a workspace's own exports
newest first, and the retention sweep, which only ever looks at jobs that still
have a file on disk.
"""

from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa

revision: str = "0032_export_jobs"
down_revision: Union[str, Sequence[str], None] = "0031_activity_feed_index"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

POLICY_NAME = "tenant_isolation"
BYPASS = "bypass"


def _predicate(column: str) -> str:
    setting = "NULLIF(current_setting('app.current_tenant', true), '')"
    branches = [f"{setting} = '{BYPASS}'"]
    branches.append(f"{column} = NULLIF({setting}, '{BYPASS}')::int")
    return "\n            OR ".join(branches)


def upgrade() -> None:
    op.create_table(
        "export_jobs",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("tenant_id", sa.Integer(), nullable=False),
        sa.Column("kind", sa.String(length=24), nullable=False),
        sa.Column(
            "status", sa.String(length=16), server_default="queued", nullable=False
        ),
        sa.Column("requested_by", sa.Integer(), nullable=True),
        sa.Column("filters", sa.JSON(), nullable=True),
        sa.Column("row_count", sa.Integer(), nullable=True),
        sa.Column(
            "truncated", sa.Boolean(), server_default=sa.text("false"), nullable=False
        ),
        sa.Column("stored_name", sa.String(length=64), nullable=True),
        sa.Column("byte_size", sa.Integer(), nullable=True),
        sa.Column("error", sa.Text(), nullable=True),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.Column("started_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("finished_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("expires_at", sa.DateTime(timezone=True), nullable=True),
        sa.ForeignKeyConstraint(["requested_by"], ["users.id"], ondelete="SET NULL"),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index("ix_export_jobs_status", "export_jobs", ["status"])
    op.create_index(
        "ix_export_jobs_tenant_created", "export_jobs", ["tenant_id", "created_at"]
    )
    op.create_index(
        "ix_export_jobs_expiry",
        "export_jobs",
        ["expires_at"],
        postgresql_where=sa.text("stored_name IS NOT NULL"),
    )

    predicate = _predicate("tenant_id")
    op.execute("ALTER TABLE export_jobs ENABLE ROW LEVEL SECURITY")
    op.execute("ALTER TABLE export_jobs FORCE ROW LEVEL SECURITY")
    op.execute(
        f"CREATE POLICY {POLICY_NAME} ON export_jobs\n"
        f"    USING ({predicate})\n"
        f"    WITH CHECK ({predicate})"
    )


def downgrade() -> None:
    op.execute(f"DROP POLICY IF EXISTS {POLICY_NAME} ON export_jobs")
    op.execute("ALTER TABLE export_jobs NO FORCE ROW LEVEL SECURITY")
    op.execute("ALTER TABLE export_jobs DISABLE ROW LEVEL SECURITY")
    op.drop_index("ix_export_jobs_expiry", table_name="export_jobs")
    op.drop_index("ix_export_jobs_tenant_created", table_name="export_jobs")
    op.drop_index("ix_export_jobs_status", table_name="export_jobs")
    op.drop_table("export_jobs")
