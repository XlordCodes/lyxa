# app/core/rls.py
"""
Row Level Security for tenant-scoped tables.

Postgres can enforce the tenant boundary itself, so a query that forgets a
tenant filter returns nothing instead of another tenant's rows. The application
sets ``app.current_tenant`` for the length of a transaction in
``app.database.set_tenant_context``, fed by ``app.core.context``.

Policy predicate, in order:

1. ``app.current_tenant`` is the literal ``bypass``. Cross-tenant work declares
   itself: Celery workers, seeders and migrations open a session that says so
   (``app.database.worker_session``), and the bearer-token lookup reads across
   tenants for the one query that has to.
2. ``tenant_id IS NULL``, but only on tables where a row without a tenant is a
   real thing. Today that is ``roles`` alone: the shared role definitions are
   seeded once for every workspace. Everywhere else the column is NOT NULL, so
   the branch is not emitted at all and a forgotten tenant_id cannot create a
   row every workspace can read.
3. Otherwise the row's tenant must equal ``app.current_tenant``.

Anything else, including a request that never resolved a tenant, matches no
rows. Failing closed is the point: before this, an unset value meant every row
in every workspace was visible, which is exactly the state of a request whose
token carried no tenant claim.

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

# The value app.current_tenant carries when the session is allowed to cross
# tenants. A tenant id is always a positive integer, so the two cannot collide.
TENANT_BYPASS = "bypass"


def tenant_scoped_tables(metadata) -> List[Tuple[str, str]]:
    """Return (table, column) pairs that carry a tenant boundary."""
    pairs: List[Tuple[str, str]] = []
    for name, table in metadata.tables.items():
        if TENANT_COLUMN in table.columns:
            pairs.append((name, TENANT_COLUMN))
    if TENANTS_TABLE in metadata.tables:
        pairs.append((TENANTS_TABLE, TENANTS_COLUMN))
    return pairs


def tenant_column_is_nullable(metadata, table: str, column: str = TENANT_COLUMN) -> bool:
    """Whether a row of this table may legitimately carry no tenant."""
    model_table = metadata.tables.get(table)
    if model_table is None or column not in model_table.columns:
        return False
    return bool(model_table.columns[column].nullable)


def policy_predicate(column: str, nullable: bool = False) -> str:
    """
    The row filter for one tenant column.

    ``nullable`` is for tables where a row with no tenant is a real thing; it
    is deliberately opt-in, so a new table cannot inherit the permissive branch
    by accident.
    """
    setting = "NULLIF(current_setting('app.current_tenant', true), '')"
    # The inner NULLIF keeps 'bypass' out of the integer cast. Postgres does not
    # promise to short-circuit OR, so a cast that could raise on the bypass
    # value would break every cross-tenant query.
    setting_as_int = f"NULLIF({setting}, '{TENANT_BYPASS}')::int"

    branches = [f"{setting} = '{TENANT_BYPASS}'"]
    if nullable:
        branches.append(f"{column} IS NULL")
    branches.append(f"{column} = {setting_as_int}")
    return "\n            OR ".join(branches)


def policy_statements(table: str, column: str, nullable: bool = False) -> List[str]:
    """The statements that turn row level security on for one table, with its policy."""
    predicate = policy_predicate(column, nullable=nullable)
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
    """The statements that take row level security off a table again."""
    return [
        f"DROP POLICY IF EXISTS {POLICY_NAME} ON {table}",
        f"ALTER TABLE {table} NO FORCE ROW LEVEL SECURITY",
        f"ALTER TABLE {table} DISABLE ROW LEVEL SECURITY",
    ]


def apply_tenant_rls(connection: Connection, metadata) -> Dict[str, int]:
    """Enable the policies. Used by the migration and by the RLS tests."""
    applied: Dict[str, int] = {}
    for table, column in tenant_scoped_tables(metadata):
        nullable = tenant_column_is_nullable(metadata, table, column)
        for statement in policy_statements(table, column, nullable=nullable):
            connection.execute(text(statement))
        applied[table] = 1
    return applied


def remove_tenant_rls(connection: Connection, metadata) -> Dict[str, int]:
    """Take tenant row level security off every tenant-scoped table. Answers one per table."""
    removed: Dict[str, int] = {}
    for table, _column in tenant_scoped_tables(metadata):
        for statement in drop_statements(table):
            connection.execute(text(statement))
        removed[table] = 1
    return removed
