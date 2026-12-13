"""
Cross-workspace reads, tested as the role the API actually connects as.

The rest of the suite connects as the database owner, which is a superuser on
the CI service, so every row level security policy is bypassed for it. That
makes the suite's own isolation checks worthless: they would pass whether the
policies exist or not. This file opens a second connection as the application
role, seeds one row per policed table for a workspace the caller does not belong
to, and asks the database - not the application - whether that row is visible.

Set RLS_APP_DATABASE_URL to a DSN for the application role (ops/init-app-role.sh
creates it). CI sets it; without it these tests skip and say so.
"""
import os
import re
import uuid
from contextlib import contextmanager

import pytest
from sqlalchemy import create_engine, text

APP_ROLE_URL = os.environ.get("RLS_APP_DATABASE_URL")
POLICY = "tenant_isolation"

# Child tables have no tenant of their own: their policy asks the parent. A probe
# row therefore has to point at a parent row in the same probe workspace, or it
# is invisible to everyone and the test would read that as isolation.
CHILD_PARENTS = {
    "invoice_items": ("invoice_id", "invoices"),
    "message_status": ("message_id", "chat_messages"),
    "reply_suggestions": ("message_id", "chat_messages"),
    "bulk_messages": ("job_id", "bulk_jobs"),
}

pytestmark = pytest.mark.skipif(
    not APP_ROLE_URL,
    reason="RLS_APP_DATABASE_URL is not set, so there is no application-role connection to test",
)


@contextmanager
def superuser_connection():
    """The owner connection the rest of the suite uses: it seeds the other workspace."""
    from app.database import engine

    with engine.connect() as connection:
        yield connection


@contextmanager
def app_role_connection():
    engine = create_engine(APP_ROLE_URL, pool_size=1, max_overflow=0)
    try:
        with engine.connect() as connection:
            yield connection
    finally:
        engine.dispose()


def _tenant_tables(connection):
    """Every table in the catalog that carries a tenant_id, the policy's own view."""
    return connection.execute(
        text(
            """
            SELECT table_name FROM information_schema.columns
            WHERE table_schema = 'public' AND column_name = 'tenant_id'
            ORDER BY table_name
            """
        )
    ).scalars().all()


def _columns(connection, table):
    return connection.execute(
        text(
            """
            SELECT column_name, data_type, udt_name, is_nullable, column_default, is_identity
            FROM information_schema.columns
            WHERE table_schema = 'public' AND table_name = :table
            ORDER BY ordinal_position
            """
        ),
        {"table": table},
    ).all()


def _allowed_literals(connection, table):
    """
    column -> the literals its CHECK constraints allow.

    A synthetic value has to satisfy the table's own CHECKs as well as its NOT
    NULLs, and the cheapest honest way to do that is to use a value the
    constraint already names rather than to guess and skip the table.
    """
    rows = connection.execute(
        text(
            """
            SELECT pg_get_constraintdef(c.oid) AS definition
            FROM pg_constraint c
            JOIN pg_class t ON t.oid = c.conrelid
            JOIN pg_namespace n ON n.oid = t.relnamespace
            WHERE n.nspname = 'public' AND t.relname = :table AND c.contype = 'c'
            """
        ),
        {"table": table},
    ).scalars().all()

    allowed = {}
    for definition in rows:
        literals = re.findall(r"'([^']*)'", definition)
        if not literals:
            continue
        for column_name in re.findall(r"\(?([a-z_][a-z0-9_]*)\)?::(?:text|character varying)", definition):
            allowed.setdefault(column_name, literals)
        for column_name in re.findall(r"\b([a-z_][a-z0-9_]*) = '[^']*'", definition):
            allowed.setdefault(column_name, literals)
    return allowed


def _vector_dimensions(connection, table, column_name):
    """The declared width of a pgvector column, from its type modifier."""
    declared = connection.execute(
        text(
            """
            SELECT format_type(a.atttypid, a.atttypmod)
            FROM pg_attribute a
            JOIN pg_class t ON t.oid = a.attrelid
            JOIN pg_namespace n ON n.oid = t.relnamespace
            WHERE n.nspname = 'public' AND t.relname = :table AND a.attname = :column
            """
        ),
        {"table": table, "column": column_name},
    ).scalar()
    match = re.search(r"\((\d+)\)", declared or "")
    return int(match.group(1)) if match else None


def _sample_value(connection, data_type, udt_name):
    """A value that satisfies a NOT NULL column of this type, or None to leave it NULL."""
    if data_type == "USER-DEFINED":
        label = connection.execute(
            text(
                """
                SELECT e.enumlabel FROM pg_type t
                JOIN pg_enum e ON e.enumtypid = t.oid
                WHERE t.typname = :name
                ORDER BY e.enumsortorder
                LIMIT 1
                """
            ),
            {"name": udt_name},
        ).scalar()
        return label
    if udt_name == "vector":
        return None  # built by the caller, which knows the column's width
    if data_type == "ARRAY":
        return "{}"
    return {
        "integer": 1,
        "bigint": 1,
        "smallint": 1,
        "numeric": 0,
        "double precision": 0,
        "real": 0,
        "boolean": False,
        "text": "rls probe",
        "character varying": "rls probe",
        "character": "x",
        "uuid": str(uuid.uuid4()),
        "timestamp with time zone": "2020-01-01T00:00:00+00:00",
        "timestamp without time zone": "2020-01-01T00:00:00",
        "date": "2020-01-01",
        "time without time zone": "00:00:00",
        "jsonb": "{}",
        "json": "{}",
        "bytea": b"",
        "inet": "127.0.0.1",
    }.get(data_type)


def _insert_probe_row(connection, table, tenant_id, overrides=None):
    """One row for `tenant_id`, with only the columns the schema forces us to name."""
    overrides = overrides or {}
    names, values, params = [], [], {}
    allowed = _allowed_literals(connection, table)
    columns = _columns(connection, table)
    vector_widths = {
        column_name: _vector_dimensions(connection, table, column_name)
        for column_name, data_type, udt_name, *_ in columns
        if udt_name == "vector"
    }
    width = next((w for w in vector_widths.values() if w), None)
    for column_name, data_type, udt_name, nullable, default, identity in columns:
        if column_name == "tenant_id":
            names.append("tenant_id")
            params["tenant_id"] = tenant_id
            values.append(":tenant_id")
            continue
        if column_name in overrides:
            key = f"o{len(names)}"
            names.append(column_name)
            params[key] = overrides[column_name]
            values.append(f":{key}")
            continue
        if identity == "YES" or default is not None:
            continue
        if nullable == "YES":
            continue
        if udt_name == "vector":
            if not width:
                raise RuntimeError(f"{table}.{column_name} is a vector of unknown width")
            sample = "[" + ",".join(["0"] * width) + "]"
        elif column_name == "dims" and width:
            sample = width
        elif column_name in allowed:
            sample = allowed[column_name][0]
        else:
            sample = _sample_value(connection, data_type, udt_name)
        if sample is None:
            raise RuntimeError(f"{table}.{column_name} is {data_type} with no default and no sample value")
        key = f"c{len(names)}"
        names.append(column_name)
        params[key] = sample
        values.append(f":{key}")
    statement = (
        f'INSERT INTO "{table}" ({", ".join(names)}) VALUES ({", ".join(values)}) RETURNING id'
    )
    return connection.execute(text(statement), params).scalar()


@pytest.fixture(scope="module")
def probe_workspaces():
    """
    Two workspaces and one row in every policed table for the second one.

    Seeded as the owner with referential triggers off: the point is a row that
    exists in workspace C, not a row that satisfies every foreign key on the way.
    """
    with superuser_connection() as connection:
        names = _tenant_tables(connection)
        connection.execute(text("SET session_replication_role = replica"))
        try:
            workspace_a = connection.execute(
                text("INSERT INTO tenants (name) VALUES ('rls probe A') RETURNING id")
            ).scalar()
            workspace_c = connection.execute(
                text("INSERT INTO tenants (name) VALUES ('rls probe C') RETURNING id")
            ).scalar()

            seeded, failed, ids = [], [], {}
            # Parents first: a child row whose parent does not exist is invisible
            # to every workspace, which would look like isolation and prove nothing.
            for table in [t for t in names if t not in CHILD_PARENTS]:
                savepoint = connection.begin_nested()
                try:
                    ids[table] = _insert_probe_row(connection, table, workspace_c)
                    savepoint.commit()
                    seeded.append(table)
                except Exception as exc:  # noqa: BLE001 - reported, not swallowed
                    savepoint.rollback()
                    failed.append(f"{table}: {type(exc).__name__}: {exc}")

            for table in [t for t in names if t in CHILD_PARENTS]:
                column, parent = CHILD_PARENTS[table]
                savepoint = connection.begin_nested()
                try:
                    if parent not in ids:
                        raise RuntimeError(f"its parent {parent} could not be seeded")
                    _insert_probe_row(connection, table, workspace_c, {column: ids[parent]})
                    savepoint.commit()
                    seeded.append(table)
                except Exception as exc:  # noqa: BLE001 - reported, not swallowed
                    savepoint.rollback()
                    failed.append(f"{table}: {type(exc).__name__}: {exc}")
            connection.execute(text("SET session_replication_role = DEFAULT"))
            connection.commit()
        finally:
            connection.execute(text("SET session_replication_role = DEFAULT"))

    yield workspace_a, workspace_c, names, seeded, failed

    with superuser_connection() as connection:
        connection.execute(text("SET session_replication_role = replica"))
        for table in names:
            connection.execute(
                text(f'DELETE FROM "{table}" WHERE tenant_id IN (:a, :c)'),
                {"a": workspace_a, "c": workspace_c},
            )
        connection.execute(
            text("DELETE FROM tenants WHERE id IN (:a, :c)"), {"a": workspace_a, "c": workspace_c}
        )
        connection.execute(text("SET session_replication_role = DEFAULT"))
        connection.commit()


def _count_as(connection, table, tenant_setting):
    """Rows of `table` visible to a session whose app.current_tenant is tenant_setting."""
    with connection.begin():
        connection.execute(text("SELECT set_config('app.current_tenant', :t, true)"), {"t": str(tenant_setting)})
        return connection.execute(text(f'SELECT count(*) FROM "{table}"')).scalar()


def test_every_policed_table_could_be_seeded(probe_workspaces):
    _, _, names, seeded, failed = probe_workspaces
    assert not failed, "these tables could not be seeded, so their isolation was not tested:\n" + "\n".join(failed)
    assert set(seeded) == set(names)


def test_a_workspace_cannot_read_another_workspaces_rows(probe_workspaces):
    workspace_a, _, names, _, _ = probe_workspaces
    with app_role_connection() as connection:
        visible = {}
        for table in names:
            visible[table] = _count_as(connection, table, workspace_a)
    leaked = {table: count for table, count in visible.items() if count}
    assert not leaked, f"as the application role in workspace {workspace_a}, these tables showed rows: {leaked}"


def test_the_seeded_workspace_can_read_its_own_rows(probe_workspaces):
    """The other half: the rows exist, so the zeros above mean hidden, not empty."""
    _, workspace_c, names, _, _ = probe_workspaces
    with app_role_connection() as connection:
        counts = {table: _count_as(connection, table, workspace_c) for table in names}
    assert all(counts.values()), f"workspace {workspace_c} could not read its own rows in {counts}"


def test_the_same_query_as_the_owner_sees_everything(probe_workspaces):
    """
    Why the rest of the suite cannot answer this question.

    The owner connection reads the other workspace's rows with no tenant set at
    all. If the API ever connected this way, every assertion above would pass
    and the data would still be readable across workspaces.
    """
    workspace_a, _, names, _, _ = probe_workspaces
    with superuser_connection() as connection:
        counts = {table: _count_as(connection, table, workspace_a) for table in names}
    assert sum(counts.values()) > 0, "the owner connection saw nothing, so this test proves nothing"


def test_a_session_with_no_tenant_set_reads_nothing(probe_workspaces):
    """An unresolved tenant is not a wildcard: the policy matches no rows."""
    with app_role_connection() as connection:
        with connection.begin():
            connection.execute(text("SELECT set_config('app.current_tenant', '', true)"))
            counts = {
                table: connection.execute(text(f'SELECT count(*) FROM "{table}"')).scalar()
                for table in _tenant_tables(connection)
            }
    assert not any(counts.values()), f"a session with no tenant set read rows from {counts}"
