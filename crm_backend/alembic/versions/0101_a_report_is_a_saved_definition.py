"""A report is a saved definition

One table. A report is not a query: it is a dataset name, a list of column keys,
a list of filters and a grouping, all validated against the registry in
app/reports/datasets.py every time it runs.

Revision ID: 0101_reports
Revises: 0100_sequences
"""

from alembic import op
import sqlalchemy as sa

revision = "0101_reports"
down_revision = "0100_sequences"
branch_labels = None
depends_on = None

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


def upgrade() -> None:
    op.create_table(
        "reports",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("tenant_id", sa.Integer(), nullable=False),
        sa.Column("name", sa.String(length=120), nullable=False),
        sa.Column("dataset", sa.String(length=40), nullable=False),
        sa.Column("columns", sa.JSON(), nullable=False),
        sa.Column("filters", sa.JSON(), nullable=False),
        sa.Column("group_by", sa.JSON(), nullable=False),
        sa.Column("created_by", sa.Integer(), sa.ForeignKey("users.id", ondelete="SET NULL"), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.UniqueConstraint("tenant_id", "name", name="uq_reports_tenant_name"),
    )
    op.create_index("ix_reports_tenant_id", "reports", ["tenant_id"])
    _isolate("reports")


def downgrade() -> None:
    _unisolate("reports")
    op.drop_index("ix_reports_tenant_id", table_name="reports")
    op.drop_table("reports")
