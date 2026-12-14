# tests/integration/test_restore_drill.py
"""
A backup that has never been restored is a hope.

This runs the repo's own restore drill against a database it builds itself: dump
it, restore it into a clean database, and require the three things that decide
whether the result is usable - the row counts match, row level security still
binds, and the application role is still fenced in after its setup is re-run.

It builds its own source database rather than dumping the test database, because
the test database is not a consistent one: some tests seed rows with
session_replication_role = replica, so it can hold rows a validated foreign key
would reject, and a restore of it would fail for a reason that has nothing to do
with the drill.
"""
import os
import subprocess
import sys
import uuid
from pathlib import Path

import pytest
from sqlalchemy import create_engine, text
from sqlalchemy.engine import make_url

BACKEND = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(BACKEND / "scripts"))

import restore_drill as drill  # noqa: E402


def _with_database(dsn: str, database: str) -> str:
    if "?" in dsn:
        head, query = dsn.split("?", 1)
        return head.rsplit("/", 1)[0] + "/" + database + "?" + query
    return dsn.rsplit("/", 1)[0] + "/" + database


def _run(args, dsn):
    env = dict(os.environ)
    env["DATABASE_URL"] = dsn
    return subprocess.run(args, cwd=str(BACKEND), env=env, capture_output=True, text=True)


@pytest.fixture
def source_database():
    """A database built by the migrations, with a few consistent rows in it."""
    base = os.environ["DATABASE_URL"]
    name = f"restore_src_{uuid.uuid4().hex[:8]}"
    admin = _with_database(base, "postgres")
    dsn = _with_database(base, name)

    admin_engine = create_engine(admin, isolation_level="AUTOCOMMIT")
    with admin_engine.connect() as connection:
        connection.execute(text(f'create database "{name}"'))
    admin_engine.dispose()

    try:
        up = _run([sys.executable, "-m", "alembic", "upgrade", "head"], dsn)
        assert up.returncode == 0, up.stderr[-2000:]

        engine = create_engine(dsn)
        with engine.begin() as connection:
            connection.execute(
                text(
                    "insert into tenants (id, name, currency) values (901, 'Restore Drill', 'INR')"
                )
            )
            # A user to own the contact: contacts.owner_id is NOT NULL.
            connection.execute(
                text(
                    "insert into roles (id, name, description) values (901, 'drill_role', 'drill') "
                    "on conflict (id) do nothing"
                )
            )
            connection.execute(
                text(
                    "insert into users (id, email, hashed_password, tenant_id, role_id) values "
                    "(901, 'drill@example.com', 'x', 901, 901)"
                )
            )
            connection.execute(
                text(
                    "insert into contacts (tenant_id, name, phone, owner_id) "
                    "values (901, 'Restore Customer', '+919000000901', 901)"
                )
            )
            connection.execute(
                text(
                    "insert into conversations (tenant_id, customer_number) "
                    "values (901, '+919000000901')"
                )
            )
        engine.dispose()
        yield dsn
    finally:
        admin_engine = create_engine(admin, isolation_level="AUTOCOMMIT")
        with admin_engine.connect() as connection:
            connection.execute(text(f'drop database if exists "{name}" with (force)'))
        admin_engine.dispose()


def test_a_dump_restores_with_its_counts_rls_and_app_role(source_database):
    app_url = os.environ.get("RLS_APP_DATABASE_URL")
    if not app_url:
        pytest.fail(
            "RLS_APP_DATABASE_URL is not set, so the restored database's tenant isolation "
            "was not checked. This fails rather than skips: a skip reports success for a "
            "check that never ran. CI sets it on the pytest step."
        )

    problems = drill.run(source_database, app_url)

    assert problems == [], "\n".join(problems)


def test_the_app_role_check_catches_a_role_that_can_bypass_rls(source_database):
    """
    The probe has to be able to fail, or it is decoration.

    A superuser is the case that matters: every tenant policy is skipped for one,
    so a restored database read through a superuser looks isolated while being
    wide open.
    """
    superuser = f"drill_super_{uuid.uuid4().hex[:6]}"
    admin_dsn = _with_database(source_database, "postgres")
    admin_engine = create_engine(admin_dsn, isolation_level="AUTOCOMMIT")
    with admin_engine.connect() as connection:
        connection.execute(
            text(f'create role "{superuser}" login password \'probe\' superuser')
        )
    admin_engine.dispose()

    try:
        parsed = make_url(source_database).set(username=superuser, password="probe")
        problems = drill.app_role_problems(parsed.render_as_string(hide_password=False))
        assert any("superuser" in problem or "BYPASSRLS" in problem for problem in problems), (
            f"the app-role probe passed a superuser, so it proves nothing: {problems}"
        )
    finally:
        admin_engine = create_engine(admin_dsn, isolation_level="AUTOCOMMIT")
        with admin_engine.connect() as connection:
            connection.execute(text(f'drop role if exists "{superuser}"'))
        admin_engine.dispose()


def test_the_count_comparison_catches_a_table_that_lost_rows():
    before = {"contacts": 3, "invoices": 2}
    after = {"contacts": 3, "invoices": 1}
    problems = drill.compare_counts(before, after)
    assert problems == ["invoices: 2 before, 1 after"], problems


def test_the_rls_check_catches_a_tenant_table_with_no_policy(source_database):
    """
    A table that carries a tenant_id and no policy is the shape a restore goes
    wrong in: the rows come back, the isolation does not.
    """
    from sqlalchemy import create_engine as _create

    engine = _create(source_database)
    with engine.begin() as connection:
        connection.execute(text("create table drill_probe (id serial primary key, tenant_id int)"))
    engine.dispose()
    try:
        problems = drill.rls_problems(source_database)
        assert any("drill_probe" in problem for problem in problems), problems
        assert any("not enabled" in problem for problem in problems), problems
    finally:
        engine = _create(source_database)
        with engine.begin() as connection:
            connection.execute(text("drop table if exists drill_probe"))
        engine.dispose()


def test_the_stream_filter_drops_only_settings_the_server_lacks():
    """
    A newer pg_dump writes a SET the older server rejects. Dropping it is the
    only tolerated edit to the stream: a setting the server does know stays, and
    so does every other statement, so a real failure still stops the restore.
    """
    sql = (
        "SET statement_timeout = 0;\n"
        "SET transaction_timeout = 0;\n"
        "SET search_path = public, pg_catalog;\n"
        "INSERT INTO public.tenants (id) VALUES (1);\n"
    )
    filtered, dropped = drill.filter_stream(sql, {"statement_timeout", "search_path"})
    assert dropped == ["transaction_timeout"]
    assert "transaction_timeout" not in filtered
    assert "SET statement_timeout = 0;" in filtered
    assert "SET search_path = public, pg_catalog;" in filtered
    assert "INSERT INTO public.tenants" in filtered
