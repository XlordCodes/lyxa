"""documents a workspace attaches to a record

Revision ID: 0025_stored_files
Revises: 0024_ai_call_cost
Create Date: 2026-12-12

Northstar carries documents, it does not issue them: a GST invoice comes from
the workspace's accounting tool and is attached here, so the record can point at
the document the tax authority actually recognises.

One table, with the tenant policy every tenant-scoped table carries.
"""

from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa

revision: str = "0025_stored_files"
down_revision: Union[str, Sequence[str], None] = "0024_ai_call_cost"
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
        "stored_files",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("tenant_id", sa.Integer(), nullable=False),
        sa.Column("filename", sa.String(length=200), nullable=False),
        sa.Column("stored_name", sa.String(length=64), nullable=False),
        sa.Column("mime_type", sa.String(length=64), nullable=False),
        sa.Column("byte_size", sa.Integer(), nullable=False),
        sa.Column("sha256", sa.String(length=64), nullable=False),
        sa.Column("uploaded_by", sa.Integer(), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.ForeignKeyConstraint(["uploaded_by"], ["users.id"], ondelete="SET NULL"),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("stored_name"),
    )
    op.create_index("ix_stored_files_tenant_id", "stored_files", ["tenant_id"])

    predicate = _predicate("tenant_id")
    op.execute("ALTER TABLE stored_files ENABLE ROW LEVEL SECURITY")
    op.execute("ALTER TABLE stored_files FORCE ROW LEVEL SECURITY")
    op.execute(
        f"CREATE POLICY {POLICY_NAME} ON stored_files\n"
        f"    USING ({predicate})\n"
        f"    WITH CHECK ({predicate})"
    )


def downgrade() -> None:
    op.execute(f"DROP POLICY IF EXISTS {POLICY_NAME} ON stored_files")
    op.execute("ALTER TABLE stored_files NO FORCE ROW LEVEL SECURITY")
    op.execute("ALTER TABLE stored_files DISABLE ROW LEVEL SECURITY")
    op.drop_index("ix_stored_files_tenant_id", table_name="stored_files")
    op.drop_table("stored_files")
