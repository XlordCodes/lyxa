"""tenant boundary fails closed

Revision ID: e5b1c7a9d2f4
Revises: 3c7d9e14b6a2
Create Date: 2026-12-10

Two changes to the tenant boundary, both about what happens when the boundary
is not set.

1. The policy predicate no longer treats "app.current_tenant is unset" as "show
   every row". Cross-tenant work now says so explicitly with the value
   'bypass', which app.database.worker_session sets for Celery tasks, seeders
   and the bearer-token lookup. An unset value, including a request that never
   resolved a tenant, matches no rows at all.

2. users, contacts and messages get NOT NULL tenant_id, and their policies drop
   the tenant_id IS NULL branch. A row that forgot its tenant used to be
   readable by every workspace; now the write fails. roles keeps both the
   nullable column and the branch, because the shared role definitions are
   seeded once with no tenant on purpose.

ALTER ... SET NOT NULL fails loudly, naming the column, if the table still
holds rows without a tenant. That is the intended behaviour: those rows are
unattributable, and guessing a workspace for them is worse than stopping.
"""

from alembic import op

revision = "e5b1c7a9d2f4"
down_revision = "3c7d9e14b6a2"
branch_labels = None
depends_on = None

# Kept static on purpose: a migration is a snapshot, not a live model scan.
# tests/integration/test_rls.py fails if this list drifts from the models.
TENANT_TABLES = [
    "roles",
    "users",
    "audit_logs",
    "contacts",
    "leads",
    "deals",
    "messages",
    "conversations",
    "chat_messages",
    "email_templates",
    "bulk_jobs",
    "email_queue",
    "message_embeddings",
    "invoices",
    "payments",
    "ledger_entries",
    "products",
    "stock_transactions",
]

# The only table where a row without a tenant is legitimate.
NULLABLE_TENANT_TABLES = {"roles"}

# Columns that become mandatory in this revision.
NOT_NULL_TABLES = ["users", "contacts", "messages"]

POLICY_NAME = "tenant_isolation"
TENANTS_TABLE = "tenants"
BYPASS = "bypass"


def _predicate(column: str, nullable: bool = False) -> str:
    setting = "NULLIF(current_setting('app.current_tenant', true), '')"
    # The inner NULLIF keeps 'bypass' out of the integer cast: Postgres does not
    # promise to short-circuit OR, so a cast that raises on 'bypass' would break
    # every cross-tenant query.
    setting_as_int = f"NULLIF({setting}, '{BYPASS}')::int"

    branches = [f"{setting} = '{BYPASS}'"]
    if nullable:
        branches.append(f"{column} IS NULL")
    branches.append(f"{column} = {setting_as_int}")
    return "\n            OR ".join(branches)


def _enable(table: str, column: str, nullable: bool = False) -> None:
    predicate = _predicate(column, nullable=nullable)
    op.execute(f"ALTER TABLE {table} ENABLE ROW LEVEL SECURITY")
    op.execute(f"ALTER TABLE {table} FORCE ROW LEVEL SECURITY")
    op.execute(f"DROP POLICY IF EXISTS {POLICY_NAME} ON {table}")
    op.execute(
        f"CREATE POLICY {POLICY_NAME} ON {table}\n"
        f"    USING ({predicate})\n"
        f"    WITH CHECK ({predicate})"
    )


def _legacy_predicate(column: str) -> str:
    """The predicate from 9f2c1a7b4e10, for downgrade."""
    return (
        "NULLIF(current_setting('app.current_tenant', true), '') IS NULL\n"
        f"            OR {column} IS NULL\n"
        f"            OR {column} = NULLIF(current_setting('app.current_tenant', true), '')::int"
    )


def _enable_legacy(table: str, column: str) -> None:
    predicate = _legacy_predicate(column)
    op.execute(f"DROP POLICY IF EXISTS {POLICY_NAME} ON {table}")
    op.execute(
        f"CREATE POLICY {POLICY_NAME} ON {table}\n"
        f"    USING ({predicate})\n"
        f"    WITH CHECK ({predicate})"
    )


def upgrade() -> None:
    for table in NOT_NULL_TABLES:
        op.execute(f"ALTER TABLE {table} ALTER COLUMN tenant_id SET NOT NULL")

    for table in TENANT_TABLES:
        _enable(table, "tenant_id", nullable=table in NULLABLE_TENANT_TABLES)
    _enable(TENANTS_TABLE, "id")


def downgrade() -> None:
    for table in [TENANTS_TABLE] + TENANT_TABLES:
        _enable_legacy(table, "tenant_id")

    for table in NOT_NULL_TABLES:
        op.execute(f"ALTER TABLE {table} ALTER COLUMN tenant_id DROP NOT NULL")
