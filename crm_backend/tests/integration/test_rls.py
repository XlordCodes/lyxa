# tests/integration/test_rls.py
"""
Row Level Security: the policies Postgres enforces once a tenant is set.

These need a real Postgres, because RLS is a database feature and SQLite would
silently ignore it. The DDL is created inside the test transaction and rolls
back with it, so the rest of the suite keeps running without policies.
"""

import asyncio
import importlib.util
import pathlib

import pytest
from sqlalchemy import text
from sqlalchemy.exc import DBAPIError

from app.authentication.deps import get_current_user
from app.authentication.router import create_access_token
from app.core import context
from app.core.config import settings
from app.core.rls import (
    TENANT_BYPASS,
    apply_tenant_rls,
    tenant_column_is_nullable,
    tenant_scoped_tables,
)
from app.database import Base, set_tenant_context
from app.models import Contact

BASELINE = "0001_baseline_baseline.py"


def _set_tenant(db, tenant_id):
    db.execute(
        text("SELECT set_config('app.current_tenant', :tenant_id, true)"),
        {"tenant_id": str(tenant_id)},
    )


def _visible_contact_names(db):
    return {contact.name for contact in db.query(Contact).all()}


@pytest.fixture
def rls_role(db_session):
    """
    Enable the policies, then run the queries as a non-superuser that does not
    own the tables.

    Postgres lets superusers and table owners past row level security, and the
    CI database user is both, so the policies would look inert without this.
    The policies have to be created while still superuser, hence the order.
    """
    apply_tenant_rls(db_session.connection(), Base.metadata)

    db_session.execute(text("CREATE ROLE rls_test_role NOLOGIN"))
    db_session.execute(text("GRANT USAGE ON SCHEMA public TO rls_test_role"))
    db_session.execute(
        text("GRANT SELECT, INSERT, UPDATE, DELETE ON ALL TABLES IN SCHEMA public TO rls_test_role")
    )
    db_session.execute(text("GRANT USAGE, SELECT ON ALL SEQUENCES IN SCHEMA public TO rls_test_role"))
    db_session.execute(text("SET ROLE rls_test_role"))

    yield

    # A failed write leaves the transaction aborted, so reset the role only
    # after clearing that, and never let teardown mask a test result.
    try:
        db_session.rollback()
    except Exception:
        pass
    try:
        db_session.execute(text("RESET ROLE"))
    except Exception:
        pass


def _load_migration(filename, module_name):
    path = pathlib.Path(__file__).resolve().parents[2] / "alembic" / "versions" / filename
    spec = importlib.util.spec_from_file_location(module_name, path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_every_tenant_table_ships_with_a_policy(db_session):
    """
    Every model carrying a tenant_id has to be covered by a tenant_isolation
    policy created by some migration.

    The baseline carries a static list of the tables it creates. A table added
    later cannot go into that list, because the baseline would then try to
    apply a policy to a table that does not exist yet when it runs, so the
    check is against the schema the migrations actually built rather than
    against one list.
    """
    modelled = {name for name, _column in tenant_scoped_tables(Base.metadata)}
    rows = db_session.execute(
        text("SELECT tablename FROM pg_policies WHERE policyname = 'tenant_isolation'")
    ).fetchall()
    with_policy = {row[0] for row in rows}
    assert modelled <= with_policy, f"no tenant policy on: {sorted(modelled - with_policy)}"


def test_the_baseline_agrees_on_which_tenant_columns_may_be_null():
    """The policy for a nullable tenant column differs, so the list has to say so."""
    module = _load_migration(BASELINE, "baseline_migration")
    for table, column, nullable in module.TENANT_TABLES:
        assert nullable == tenant_column_is_nullable(Base.metadata, table, column), table


def test_the_only_tenant_column_that_may_be_null_is_a_role():
    """
    A nullable tenant column plus the old policy meant a row that forgot its
    tenant was readable by every workspace. Only the shared role definitions
    are allowed to carry no tenant now.
    """
    nullable = {
        name
        for name, column in tenant_scoped_tables(Base.metadata)
        if tenant_column_is_nullable(Base.metadata, name, column)
    }
    assert nullable == {"roles"}


def test_policies_are_created_for_every_tenant_table(db_session):
    applied = apply_tenant_rls(db_session.connection(), Base.metadata)
    assert "contacts" in applied
    assert "tenants" in applied

    policies = db_session.execute(
        text("SELECT tablename FROM pg_policies WHERE policyname = 'tenant_isolation'")
    ).fetchall()
    assert len(policies) >= len(applied)


def test_cross_tenant_reads_are_blocked(db_session, test_user, rls_role):
    # Rows for two workspaces, written by cross-tenant work: the loader has to
    # declare the bypass to seed them at all.
    _set_tenant(db_session, TENANT_BYPASS)
    db_session.add_all([
        Contact(tenant_id=1, name="Tenant One", phone="+910000000001", owner_id=test_user.id),
        Contact(tenant_id=2, name="Tenant Two", phone="+910000000002", owner_id=test_user.id),
    ])
    db_session.commit()

    _set_tenant(db_session, 1)
    assert _visible_contact_names(db_session) == {"Tenant One"}

    _set_tenant(db_session, 2)
    assert _visible_contact_names(db_session) == {"Tenant Two"}

    # Nothing set: no rows. This is a request whose token never resolved a
    # tenant, and it used to see every workspace's rows.
    _set_tenant(db_session, "")
    assert _visible_contact_names(db_session) == set()

    # Cross-tenant work says so out loud, and then it sees everything.
    _set_tenant(db_session, TENANT_BYPASS)
    assert _visible_contact_names(db_session) == {"Tenant One", "Tenant Two"}


def test_writes_into_another_tenant_are_rejected(db_session, test_user, rls_role):
    _set_tenant(db_session, 1)

    # The refusal has to be the policy's, not any error at all. Bare Exception
    # accepted a TypeError from a broken model, a connection failure, or a
    # constraint that happened to fire first, so the test proved nothing about
    # row level security on the day it mattered.
    with pytest.raises(DBAPIError, match="row-level security policy"):
        db_session.add(
            Contact(tenant_id=2, name="Smuggled", phone="+910000000003", owner_id=test_user.id)
        )
        db_session.commit()

    db_session.rollback()


def test_tenant_context_is_transaction_local(db_session):
    previous = context.get_tenant_id()
    context.set_tenant_id(7)
    try:
        set_tenant_context(db_session, None, db_session.connection())
        value = db_session.execute(
            text("SELECT current_setting('app.current_tenant', true)")
        ).scalar()
        assert value == "7"
    finally:
        context.set_tenant_id(previous)


def test_get_current_user_sets_the_tenant_from_the_database(db_session, test_user, monkeypatch):
    seen = {}
    monkeypatch.setattr(
        "app.authentication.deps.set_tenant_id",
        lambda tenant_id: seen.setdefault("tenant", tenant_id),
    )

    token = create_access_token({"sub": test_user.email})
    user = asyncio.run(get_current_user(token=token, db=db_session))

    assert user.id == test_user.id
    assert seen["tenant"] == test_user.tenant_id


def test_the_app_role_connection_is_isolated():
    """
    The deployment path: connect as a plain LOGIN role, the way
    ops/init-app-role.sh sets the API up, and check the policies from there.

    Uses its own engine because the rows have to be committed for a second
    connection to see them, so it cleans up after itself.
    """
    from sqlalchemy import create_engine
    from sqlalchemy.engine import make_url

    url = make_url(settings.DATABASE_URL)
    password = "ci_app_role_password"
    admin = create_engine(settings.DATABASE_URL)

    with admin.begin() as conn:
        # DROP OWNED clears the grants too, or the role cannot be dropped.
        conn.execute(text(
            "DO $$ BEGIN "
            "IF EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'crm_app_test') THEN "
            "EXECUTE 'DROP OWNED BY crm_app_test'; "
            "EXECUTE 'DROP ROLE crm_app_test'; "
            "END IF; END $$;"
        ))
        conn.execute(text(f"CREATE ROLE crm_app_test LOGIN PASSWORD '{password}'"))
        conn.execute(text("GRANT USAGE ON SCHEMA public TO crm_app_test"))
        conn.execute(
            text("GRANT SELECT, INSERT, UPDATE, DELETE ON ALL TABLES IN SCHEMA public TO crm_app_test")
        )
        conn.execute(text("GRANT USAGE, SELECT ON ALL SEQUENCES IN SCHEMA public TO crm_app_test"))
        apply_tenant_rls(conn, Base.metadata)
        owner_id = conn.execute(
            text(
                "INSERT INTO users (name, email, hashed_password, tenant_id) "
                "VALUES ('RLS Role Test', 'rls-role-test@example.com', 'x', 1) RETURNING id"
            )
        ).scalar()

    app_engine = create_engine(url.set(username="crm_app_test", password=password))
    try:
        with app_engine.begin() as conn:
            # The seeding step writes rows for two workspaces, which is
            # cross-tenant work, so it declares the bypass.
            conn.execute(text("SELECT set_config('app.current_tenant', 'bypass', true)"))
            conn.execute(
                text(
                    "INSERT INTO contacts (tenant_id, name, owner_id) VALUES "
                    "(1, 'App Role One', :owner), (2, 'App Role Two', :owner)"
                ),
                {"owner": owner_id},
            )

            conn.execute(text("SELECT set_config('app.current_tenant', '1', true)"))
            names = {
                row[0]
                for row in conn.execute(text("SELECT name FROM contacts WHERE name LIKE 'App Role %'"))
            }
            assert names == {"App Role One"}
    finally:
        app_engine.dispose()
        with admin.begin() as conn:
            conn.execute(text("DELETE FROM contacts WHERE name LIKE 'App Role %'"))
            conn.execute(text("DELETE FROM users WHERE email = 'rls-role-test@example.com'"))
            conn.execute(text(
                "DO $$ BEGIN "
                "IF EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'crm_app_test') THEN "
                "EXECUTE 'DROP OWNED BY crm_app_test'; "
                "EXECUTE 'DROP ROLE crm_app_test'; "
                "END IF; END $$;"
            ))
        admin.dispose()


def test_the_request_path_arms_the_tenant_on_the_transaction_it_already_opened(
    db_session, test_user
):
    """
    The regression this guards: the tenant used to be set after the user lookup
    had already started the transaction, and after_begin never fires twice, so
    the whole request ran under whatever the token said, or under nothing.
    """
    token = create_access_token({"sub": test_user.email})
    asyncio.run(get_current_user(token=token, db=db_session))

    value = db_session.execute(
        text("SELECT current_setting('app.current_tenant', true)")
    ).scalar()
    assert value == str(test_user.tenant_id)


@pytest.mark.asyncio
async def test_a_request_runs_as_its_own_workspace_under_the_policy(
    client, db_session, test_user, auth_headers
):
    """
    End to end, as a plain role: the request resolves the caller across tenants,
    then runs the handler inside that caller's tenant.

    Without the identity-lookup bypass the lookup itself returns nothing under
    the policy and every authenticated request 401s. Without the tenant being
    applied afterwards the handler runs unscoped.
    """
    db_session.add_all([
        Contact(tenant_id=test_user.tenant_id, name="Request One", phone="+910000000011", owner_id=test_user.id),
        Contact(tenant_id=test_user.tenant_id + 100000, name="Request Two", phone="+910000000012", owner_id=test_user.id),
    ])
    db_session.commit()

    apply_tenant_rls(db_session.connection(), Base.metadata)
    db_session.execute(text("CREATE ROLE rls_request_role NOLOGIN"))
    db_session.execute(text("GRANT USAGE ON SCHEMA public TO rls_request_role"))
    db_session.execute(
        text("GRANT SELECT, INSERT, UPDATE, DELETE ON ALL TABLES IN SCHEMA public TO rls_request_role")
    )
    db_session.execute(text("GRANT USAGE, SELECT ON ALL SEQUENCES IN SCHEMA public TO rls_request_role"))
    db_session.execute(text("SET ROLE rls_request_role"))

    try:
        response = await client.get("/v1/api/contacts", headers=auth_headers)
        assert response.status_code == 200, response.text
        names = {row["name"] for row in response.json()}
        assert "Request One" in names
        assert "Request Two" not in names
    finally:
        try:
            db_session.rollback()
        except Exception:
            pass
        try:
            db_session.execute(text("RESET ROLE"))
        except Exception:
            pass


def test_every_policy_is_forced_not_only_enabled(db_session):
    """
    FORCE is what makes the policy apply to the table's owner.

    This matters more than it looks: migrations run as the application role, so
    the application role owns every table it creates, and Postgres lets an owner
    past row level security unless the table says FORCE. So a table with a policy
    and no FORCE is a table with no isolation at all in production - and the
    suite would not have noticed, because the only existing guard checks that a
    policy exists.
    """
    rows = db_session.execute(
        text(
            "SELECT c.relname, c.relrowsecurity, c.relforcerowsecurity "
            "FROM pg_class c "
            "WHERE c.relkind = 'r' "
            "AND EXISTS (SELECT 1 FROM pg_policies p "
            "            WHERE p.tablename = c.relname AND p.policyname = 'tenant_isolation')"
        )
    ).fetchall()

    assert rows, "no tenant policies found at all; the guard would pass for the wrong reason"

    not_enabled = [name for name, enabled, _forced in rows if not enabled]
    not_forced = [name for name, _enabled, forced in rows if not forced]
    assert not not_enabled, f"row level security is not enabled on: {sorted(not_enabled)}"
    assert not not_forced, (
        "row level security is not FORCEd on: "
        f"{sorted(not_forced)}. The migration that created these tables needs "
        "'ALTER TABLE ... FORCE ROW LEVEL SECURITY'; without it the table's owner "
        "- which in production is the application role, because it runs the "
        "migrations - reads every workspace's rows."
    )
