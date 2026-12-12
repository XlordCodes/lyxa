"""segments, and campaigns that remember what they were

Revision ID: 0020_segments_campaigns
Revises: 0019_workspace_modules
Create Date: 2026-12-12

A campaign used to be a list of numbers typed into a form. There was no way to
say "everyone who agreed to marketing and has not bought in 90 days", nothing
remembered why a person was in a send, and the template variables were the same
for every recipient.

- ``segments`` holds a saved, readable description of who a campaign is for.
- ``bulk_jobs`` gains the campaign's own name, the segment it was built from,
  and the personalisation tokens, so a job can be explained months later.

``segment_id`` is ON DELETE SET NULL: deleting a segment must not delete the
record of a campaign that already went out.
"""

from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa

revision: str = "0020_segments_campaigns"
down_revision: Union[str, Sequence[str], None] = "0019_workspace_modules"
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
        "segments",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("tenant_id", sa.Integer(), nullable=False),
        sa.Column("name", sa.String(length=120), nullable=False),
        sa.Column("definition", sa.JSON(), nullable=False),
        sa.Column("created_by", sa.Integer(), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.ForeignKeyConstraint(["created_by"], ["users.id"], ondelete="SET NULL"),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("tenant_id", "name", name="uq_segments_tenant_name"),
    )
    op.create_index("ix_segments_tenant_id", "segments", ["tenant_id"])

    predicate = _predicate("tenant_id")
    op.execute("ALTER TABLE segments ENABLE ROW LEVEL SECURITY")
    op.execute("ALTER TABLE segments FORCE ROW LEVEL SECURITY")
    op.execute(
        f"CREATE POLICY {POLICY_NAME} ON segments\n"
        f"    USING ({predicate})\n"
        f"    WITH CHECK ({predicate})"
    )

    op.add_column("bulk_jobs", sa.Column("name", sa.String(length=160), nullable=True))
    op.add_column("bulk_jobs", sa.Column("segment_id", sa.Integer(), nullable=True))
    op.add_column("bulk_jobs", sa.Column("personalisation", sa.JSON(), nullable=True))
    op.create_foreign_key(
        "fk_bulk_jobs_segment_id", "bulk_jobs", "segments", ["segment_id"], ["id"], ondelete="SET NULL"
    )


def downgrade() -> None:
    op.drop_constraint("fk_bulk_jobs_segment_id", "bulk_jobs", type_="foreignkey")
    op.drop_column("bulk_jobs", "personalisation")
    op.drop_column("bulk_jobs", "segment_id")
    op.drop_column("bulk_jobs", "name")
    op.execute(f"DROP POLICY IF EXISTS {POLICY_NAME} ON segments")
    op.execute("ALTER TABLE segments NO FORCE ROW LEVEL SECURITY")
    op.execute("ALTER TABLE segments DISABLE ROW LEVEL SECURITY")
    op.drop_index("ix_segments_tenant_id", table_name="segments")
    op.drop_table("segments")
