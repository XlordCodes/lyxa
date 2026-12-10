# app/core/rls.py
"""
Row Level Security for tenant-scoped tables.

Postgres can enforce the tenant boundary itself, so a query that forgets a
tenant filter returns nothing instead of another tenant's rows. The application
sets ``app.current_tenant`` for the length of a transaction in
``app.database.set_tenant_context``, fed by ``app.core.context``.

Policy predicate, in order:

1. ``app.current_tenant`` is unset. Migrations, seeders and Celery workers run
   outside a request and legitimately cross tenants, so they pass through.
   Authenticated request traffic always sets it, which is where a cross-tenant
   read could come from.
2. ``tenant_id IS NULL``. Global rows, such as the shared role definitions
   seeded once for every workspace, belong to no tenant.
3. Otherwise the row's tenant must equal ``app.current_tenant``.

The same predicate is used for reads (USING) and writes (WITH CHECK), so a row
cannot be written into a tenant the caller is not acting as.

Table discovery is dynamic here so new models are covered by the tests. The
migration keeps a static list on purpose, and a test compares the two.
"""

from typing import Dict, List, Tuple

from sqlalchemy import text
from sqlalchemy.engine import Connection

TENANT_COLUMN = "tenant_id"
POLICY_NAME = "tenant_isolation"
TENANTS_TABLE = "tenants"
TENANTS_COLUMN = "id"


def tenant_scoped_tables(metadata) -> List[Tuple[str, str]]:
    """Return (table, column) pairs that carry a tenant boundary."""
    pairs: List[Tuple[str, str]] = []
    for name, table in metadata.tables.items():
        if TENANT_COLUMN in table.columns:
            pairs.append((name, TENANT_COLUMN))
    if TENANTS_TABLE in metadata.tables:
        pairs.append((TENANTS_TABLE, TENANTS_COLUMN))
    return pairs


def policy_predicate(column: str) -> str:
    return (
        "NULLIF(current_setting('app.current_tenant', true), '') IS NULL\n"
        f"            OR {column} IS NULL\n"
        f"            OR {column} = NULLIF(current_setting('app.current_tenant', true), '')::int"
    )


def policy_statements(table: str, column: str) -> List[str]:
    predicate = policy_predicate(column)
    return [
        f"ALTER TABLE {table} ENABLE ROW LEVEL SECURITY",
        f"ALTER TABLE {table} FORCE ROW LEVEL SECURITY",
        f"DROP POLICY IF EXISTS {POLICY_NAME} ON {table}",
        (
            f"CREATE POLICY {POLICY_NAME} ON {table}\n"
            f"    USING ({predicate})\n"
            f"    WITH CHECK ({predicate})"
        ),
    ]


def drop_statements(table: str) -> List[str]:
    return [
        f"DROP POLICY IF EXISTS {POLICY_NAME} ON {table}",
        f"ALTER TABLE {table} NO FORCE ROW LEVEL SECURITY",
        f"ALTER TABLE {table} DISABLE ROW LEVEL SECURITY",
    ]


def apply_tenant_rls(connection: Connection, metadata) -> Dict[str, int]:
    """Enable the policies. Used by the migration and by the RLS tests."""
    applied: Dict[str, int] = {}
    for table, column in tenant_scoped_tables(metadata):
        for statement in policy_statements(table, column):
            connection.execute(text(statement))
        applied[table] = 1
    return applied


def remove_tenant_rls(connection: Connection, metadata) -> Dict[str, int]:
    removed: Dict[str, int] = {}
    for table, _column in tenant_scoped_tables(metadata):
        for statement in drop_statements(table):
            connection.execute(text(statement))
        removed[table] = 1
    return removed
