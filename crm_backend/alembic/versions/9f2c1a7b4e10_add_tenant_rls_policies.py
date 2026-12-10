"""tenant row level security policies

Revision ID: 9f2c1a7b4e10
Revises: c193488fe679
Create Date: 2026-12-10

Enables row level security on every table that carries a tenant_id and adds a
tenant_isolation policy. The tenants table is matched on its own id.

The predicate allows rows through when app.current_tenant is unset (migrations,
seeders, Celery workers outside a request) or when tenant_id IS NULL (global
rows such as the shared role definitions); otherwise the row's tenant must
match the caller's. Reads and writes use the same predicate.

The application sets app.current_tenant per transaction in
app.database.set_tenant_context, fed by app.core.context.
"""

from alembic import op

revision = "9f2c1a7b4e10"
down_revision = "c193488fe679"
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

POLICY_NAME = "tenant_isolation"
TENANTS_TABLE = "tenants"


def _predicate(column: str) -> str:
    return (
        "NULLIF(current_setting('app.current_tenant', true), '') IS NULL\n"
        f"            OR {column} IS NULL\n"
        f"            OR {column} = NULLIF(current_setting('app.current_tenant', true), '')::int"
    )


def _enable(table: str, column: str) -> None:
    predicate = _predicate(column)
    op.execute(f"ALTER TABLE {table} ENABLE ROW LEVEL SECURITY")
    op.execute(f"ALTER TABLE {table} FORCE ROW LEVEL SECURITY")
    op.execute(f"DROP POLICY IF EXISTS {POLICY_NAME} ON {table}")
    op.execute(
        f"CREATE POLICY {POLICY_NAME} ON {table}\n"
        f"    USING ({predicate})\n"
        f"    WITH CHECK ({predicate})"
    )


SUPERUSER_WARNING = """
DO $$
BEGIN
    IF (SELECT rolsuper FROM pg_roles WHERE rolname = current_user) THEN
        RAISE NOTICE 'Current role is a superuser. Postgres lets superusers past row level security, so these policies only take effect once the application connects as a normal role.';
    END IF;
END
$$;
"""


def upgrade() -> None:
    op.execute(SUPERUSER_WARNING)
    for table in TENANT_TABLES:
        _enable(table, "tenant_id")
    _enable(TENANTS_TABLE, "id")


def downgrade() -> None:
    for table in [TENANTS_TABLE] + TENANT_TABLES:
        op.execute(f"DROP POLICY IF EXISTS {POLICY_NAME} ON {table}")
        op.execute(f"ALTER TABLE {table} NO FORCE ROW LEVEL SECURITY")
        op.execute(f"ALTER TABLE {table} DISABLE ROW LEVEL SECURITY")
