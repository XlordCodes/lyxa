"""a record carries files

A contact or a company can carry documents - a signed order, an ID, a tax
certificate - and the bytes are the ones stored_files already holds, so this is a
link rather than a second copy. One row per record and file: attaching the same
file twice is one link, because two links show the document twice and deleting one
leaves the other.

record_id is not a foreign key: one column points at two tables, and the service
checks the record exists in the workspace before writing the link.

Revision ID: 0093_a_record_carries_files
Revises: 0092_an_invoice_reads_the_book
"""

from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa

revision: str = "0093_a_record_carries_files"
down_revision: Union[str, None] = "0092_an_invoice_reads_the_book"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

POLICY_NAME = "tenant_isolation"
BYPASS = "bypass"


def _predicate(column: str) -> str:
    setting = "NULLIF(current_setting('app.current_tenant', true), '')"
    branches = [
        f"{setting} = '{BYPASS}'",
        f"{column} = NULLIF({setting}, '{BYPASS}')::int",
    ]
    return "\n            OR ".join(branches)


def upgrade() -> None:
    op.create_table(
        "record_attachments",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column(
            "tenant_id",
            sa.Integer(),
            sa.ForeignKey("tenants.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("entity", sa.String(length=16), nullable=False),
        sa.Column("record_id", sa.Integer(), nullable=False),
        sa.Column(
            "file_id",
            sa.Integer(),
            sa.ForeignKey("stored_files.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column(
            "created_by", sa.Integer(), sa.ForeignKey("users.id", ondelete="SET NULL"), nullable=True
        ),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.UniqueConstraint(
            "tenant_id", "entity", "record_id", "file_id", name="uq_record_attachment_once"
        ),
    )
    op.create_index("ix_record_attachments_tenant_id", "record_attachments", ["tenant_id"])
    op.create_index(
        "ix_record_attachments_record", "record_attachments", ["tenant_id", "entity", "record_id"]
    )

    predicate = _predicate("tenant_id")
    op.execute("ALTER TABLE record_attachments ENABLE ROW LEVEL SECURITY")
    op.execute("ALTER TABLE record_attachments FORCE ROW LEVEL SECURITY")
    op.execute(
        f"CREATE POLICY {POLICY_NAME} ON record_attachments\n"
        f"    USING ({predicate})\n"
        f"    WITH CHECK ({predicate})"
    )


def downgrade() -> None:
    op.execute(f"DROP POLICY IF EXISTS {POLICY_NAME} ON record_attachments")
    op.execute("ALTER TABLE record_attachments NO FORCE ROW LEVEL SECURITY")
    op.execute("ALTER TABLE record_attachments DISABLE ROW LEVEL SECURITY")
    op.drop_index("ix_record_attachments_record", table_name="record_attachments")
    op.drop_index("ix_record_attachments_tenant_id", table_name="record_attachments")
    op.drop_table("record_attachments")
