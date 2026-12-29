"""A credit note takes money off an invoice

Revision ID: 0097_credit_notes
Revises: 0096_deal_currency
"""

from alembic import op
import sqlalchemy as sa

#: The policy every tenant table carries: a session sees its own workspace, and
#: the role that manages workspaces sees all of them. Copied from 0095 because a
#: table without it is readable across workspaces, which is the one thing this
#: schema is built to prevent.
BYPASS = "bypass"
POLICY_NAME = "tenant_isolation"


def _predicate(column: str) -> str:
    setting = "NULLIF(current_setting('app.current_tenant', true), '')"
    branches = [
        f"{setting} = '{BYPASS}'",
        f"{column} = NULLIF({setting}, '{BYPASS}')::int",
    ]
    return "\n            OR ".join(branches)


def _isolate(table: str) -> None:
    predicate = _predicate("tenant_id")
    op.execute(f"ALTER TABLE {table} ENABLE ROW LEVEL SECURITY")
    op.execute(f"ALTER TABLE {table} FORCE ROW LEVEL SECURITY")
    op.execute(
        f"CREATE POLICY {POLICY_NAME} ON {table}\n"
        f"    USING ({predicate})\n"
        f"    WITH CHECK ({predicate})"
    )


def _unisolate(table: str) -> None:
    op.execute(f"DROP POLICY IF EXISTS {POLICY_NAME} ON {table}")
    op.execute(f"ALTER TABLE {table} NO FORCE ROW LEVEL SECURITY")
    op.execute(f"ALTER TABLE {table} DISABLE ROW LEVEL SECURITY")

revision = "0097_credit_notes"
down_revision = "0096_a_deal_knows_its_currency"
branch_labels = None
depends_on = None


def upgrade() -> None:
    """
    A new table, no backfill.

    Nothing in the product could record a reduction before this, so there is no
    earlier row to move: an invoice that was adjusted was either voided or paid
    down, and both of those already say what happened.
    """
    op.create_table(
        "credit_notes",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("tenant_id", sa.Integer(), nullable=False),
        sa.Column("invoice_id", sa.Integer(), sa.ForeignKey("invoices.id"), nullable=False),
        sa.Column("number", sa.String(length=64), nullable=False),
        sa.Column("amount", sa.Numeric(10, 2), nullable=False),
        sa.Column("currency", sa.String(length=3), nullable=False),
        sa.Column("reason", sa.String(length=200), nullable=False),
        sa.Column("created_by", sa.Integer(), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now()),
    )
    op.create_index("ix_credit_notes_id", "credit_notes", ["id"])
    op.create_index("ix_credit_notes_tenant_id", "credit_notes", ["tenant_id"])
    op.create_index("ix_credit_notes_invoice_id", "credit_notes", ["invoice_id"])
    op.create_index("ix_credit_notes_tenant_invoice", "credit_notes", ["tenant_id", "invoice_id"])
    _isolate("credit_notes")


def downgrade() -> None:
    _unisolate("credit_notes")
    op.drop_index("ix_credit_notes_tenant_invoice", table_name="credit_notes")
    op.drop_index("ix_credit_notes_invoice_id", table_name="credit_notes")
    op.drop_index("ix_credit_notes_tenant_id", table_name="credit_notes")
    op.drop_index("ix_credit_notes_id", table_name="credit_notes")
    op.drop_table("credit_notes")
