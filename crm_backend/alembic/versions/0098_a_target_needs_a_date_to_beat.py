"""A target needs a date to beat

Two things were missing for "did we hit the number this quarter":

1. A deal records that it is won, but not when. The only "when" is an audit row,
   so nothing could count what was won inside a period. This adds deals.closed_at
   and backfills it from the audit trail where the trail has a close.
2. There was no target at all - the weighted forecast existed with nothing to
   compare it against.

Revision ID: 0098_targets_and_closed_at
Revises: 0097_credit_notes
"""

from alembic import op
import sqlalchemy as sa

revision = "0098_targets_and_closed_at"
down_revision = "0097_credit_notes"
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
    op.add_column("deals", sa.Column("closed_at", sa.DateTime(timezone=True), nullable=True))

    # Backfill from the trail, which is the only record of when a deal closed.
    # A deal that closed and was reopened and closed again gets the latest close;
    # a deal with no close row keeps NULL rather than being guessed into a period,
    # and the reader treats NULL as "not counted in any period" rather than
    # silently filing it under the day the row was created.
    op.execute(
        """
        UPDATE deals d
           SET closed_at = a.created_at
          FROM (
                SELECT entity_id, max(created_at) AS created_at
                  FROM audit_logs
                 WHERE entity = 'Deal' AND action = 'close'
                 GROUP BY entity_id
               ) a
         WHERE a.entity_id = d.id
        """
    )

    op.create_table(
        "sales_targets",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("tenant_id", sa.Integer(), nullable=False),
        sa.Column("owner_id", sa.Integer(), nullable=True),
        sa.Column("period_start", sa.Date(), nullable=False),
        sa.Column("period_end", sa.Date(), nullable=False),
        sa.Column("amount_cents", sa.BigInteger(), nullable=False),
        sa.Column("currency", sa.String(length=3), nullable=False, server_default="INR"),
        sa.Column("created_by", sa.Integer(), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now()),
        sa.UniqueConstraint(
            "tenant_id", "owner_id", "period_start", "currency", name="uq_sales_targets_period"
        ),
    )
    op.create_index("ix_sales_targets_id", "sales_targets", ["id"])
    op.create_index("ix_sales_targets_tenant_id", "sales_targets", ["tenant_id"])
    op.create_index("ix_sales_targets_owner_id", "sales_targets", ["owner_id"])
    op.create_index("ix_deals_closed_at", "deals", ["closed_at"])
    _isolate("sales_targets")


def downgrade() -> None:
    _unisolate("sales_targets")
    op.drop_index("ix_deals_closed_at", table_name="deals")
    op.drop_index("ix_sales_targets_owner_id", table_name="sales_targets")
    op.drop_index("ix_sales_targets_tenant_id", table_name="sales_targets")
    op.drop_index("ix_sales_targets_id", table_name="sales_targets")
    op.drop_table("sales_targets")
    op.drop_column("deals", "closed_at")
