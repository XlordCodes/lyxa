"""
Every tenant-scoped table carries a forced policy, checked against the catalog.

The application filters rows by workspace, but the guarantee is the database's.
A new table with a tenant_id and no policy would look fine in review and read
across workspaces at runtime, so the catalog is the thing asserted here.
"""
import re
from contextlib import contextmanager

import pytest
from sqlalchemy import text

import app.models  # noqa: F401  (registers every model on Base.metadata)
from app.database import Base

POLICY = "tenant_isolation"

TENANT_TABLES = sorted(
    name for name, table in Base.metadata.tables.items() if "tenant_id" in table.columns
)


def _catalog(connection):
    rows = connection.execute(
        text(
            """
            SELECT c.relname,
                   c.relrowsecurity,
                   c.relforcerowsecurity,
                   p.polname,
                   pg_get_expr(p.polqual, p.polrelid) AS using_expression,
                   pg_get_expr(p.polwithcheck, p.polrelid) AS check_expression
            FROM pg_class c
            JOIN pg_namespace n ON n.oid = c.relnamespace
            LEFT JOIN pg_policy p ON p.polrelid = c.oid AND p.polname = :policy
            WHERE n.nspname = 'public' AND c.relkind = 'r'
            """
        ),
        {"policy": POLICY},
    ).all()
    return {row[0]: row for row in rows}


def test_there_are_tenant_tables_to_check():
    assert TENANT_TABLES, "no table in the models carries a tenant_id"


@pytest.mark.parametrize("table", TENANT_TABLES)
def test_each_tenant_table_has_a_forced_policy(table):
    with engine_connection() as connection:
        row = _catalog(connection).get(table)
    assert row is not None, f"{table} is not in the database"
    _, enabled, forced, policy, using_expression, check_expression = row
    assert enabled, f"{table} does not have row level security enabled"
    assert forced, f"{table} does not FORCE row level security, so its owner bypasses it"
    assert policy == POLICY, f"{table} has no policy named {POLICY}"
    assert using_expression, f"{table}'s policy has no USING expression"
    assert check_expression, f"{table}'s policy has no WITH CHECK expression"


#: The branch that lets a declared cross-tenant session read anything. Every
#: policy that carries the predicate itself has it, and a policy without it
#: matches nothing when a worker or a sweep runs - an outage, not a leak, and
#: silent because the queries simply return no rows.
BYPASS_EQUALS = re.compile(r"(?<![!<>])=\s*'bypass'::text")


@pytest.mark.parametrize("table", TENANT_TABLES)
def test_the_stored_policy_still_allows_a_declared_cross_tenant_session(table):
    """
    The class this guards: a policy predicate copied into a migration that lost
    the bypass branch.

    Nineteen migrations carry a copy of the predicate rather than importing it
    from app.core.rls, so a copy can go stale. Stripping the branch from one of
    them makes the stored policy match nothing in a bypass session: workers,
    the retention sweep and every Celery task see no rows at all, and nothing in
    the suite noticed, because a USING expression that is merely non-empty
    passes the checks above.

    The assertion is the equality disjunct, not the word: 'bypass' also appears
    inside the NULLIF(..., 'bypass')::int cast guard that every policy has, so a
    substring search would clear a policy that had lost the real branch.
    """
    with engine_connection() as connection:
        row = _catalog(connection).get(table)
    assert row is not None, f"{table} is not in the database"
    using_expression = row[4]
    assert using_expression, f"{table}'s policy has no USING expression"
    assert BYPASS_EQUALS.search(using_expression), (
        f"{table}'s stored policy has lost the cross-tenant branch "
        f"(current_setting('app.current_tenant', true) = 'bypass'). This is the "
        f"copied-predicate class: a migration wrote its own copy of the policy "
        f"instead of importing app.core.rls.policy_statements, and the copy is "
        f"stale. A session that declares itself cross-tenant - every Celery "
        f"worker, the retention sweep, the embedding backfill - would read no "
        f"rows of this table at all. Stored expression: {using_expression}"
    )


def test_every_table_with_a_tenant_column_has_a_policy():
    """
    The database's own list, not the models'.

    The parametrised test above only covers tables that have a model, so a table
    created by a migration without one - export_jobs is the one that exists today
    - would slip past it. This reads the catalog instead, which is the only list
    that cannot be out of date.
    """
    with engine_connection() as connection:
        with_tenant_column = connection.execute(
            text(
                """
                SELECT table_name FROM information_schema.columns
                WHERE table_schema = 'public' AND column_name = 'tenant_id'
                ORDER BY table_name
                """
            )
        ).scalars().all()
        catalog = _catalog(connection)

    assert with_tenant_column, "no table in the database has a tenant_id column"
    unprotected = [
        table
        for table in with_tenant_column
        if table not in catalog
        or not catalog[table][1]
        or not catalog[table][2]
        or catalog[table][3] != POLICY
    ]
    assert not unprotected, (
        "these tables carry a tenant_id but are not protected by a forced "
        f"{POLICY} policy: {unprotected}"
    )


@contextmanager
def engine_connection():
    """A plain connection to the database this suite runs against."""
    from app.database import engine

    with engine.connect() as connection:
        yield connection
