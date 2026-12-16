# tests/integration/test_rls.py
"""
Row Level Security: the policies Postgres enforces once a tenant is set.

These need a real Postgres, because RLS is a database feature and SQLite would
silently ignore it. The DDL is created inside the test transaction and rolls
back with it, so the rest of the suite keeps running without policies.
"""

import asyncio
import contextlib
import importlib.util
import pathlib

import pytest
import sqlalchemy as sa
from sqlalchemy import text
from sqlalchemy.orm import sessionmaker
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
    """
    Only the contacts this test seeds.

    Comparing the whole table made the assertion depend on a clean database: other
    tests commit rows into the same one, and a leftover contact from any of them
    failed a test about row level security. The policy is what this reads.
    """
    return {
        contact.name
        for contact in db.query(Contact).filter(Contact.phone.like("+9100000000%")).all()
    }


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


# =============================================================================
# The child tables that carry customer data
# =============================================================================
#
# These used to have no tenant of their own: every read went through the parent,
# so the product behaved, but the policy could not filter them and the app role
# could read another workspace's rows from them directly. Each one now carries
# tenant_id, and this proves the policy bites on the table itself rather than on
# the query that happens to join through the parent.

CHILD_TABLES = {
    # table: (parent table, foreign key column, parent model)
    "invoice_items": ("invoices", "invoice_id"),
    "quote_items": ("quotes", "quote_id"),
    "invoice_schedule_items": ("invoice_schedules", "schedule_id"),
    "bulk_messages": ("bulk_jobs", "job_id"),
    "reply_suggestions": ("chat_messages", "message_id"),
}


def _seed_child_rows(db, tenant_id: int, marker: str) -> None:
    """One row of every child table, for one tenant, with its parent."""
    from app.models.bulk import BulkJob, BulkMessage
    from app.models.crm import Contact
    from app.models.chat import ChatMessage
    from app.models.extensions import ReplySuggestion
    from app.models.finance import Invoice, InvoiceItem
    from app.models.quote import Quote, QuoteItem
    from app.models.recurring import InvoiceSchedule, InvoiceScheduleItem
    from app.models.auth import User

    user = User(
        email=f"rls_{tenant_id}_{marker}@example.com",
        hashed_password="x",
        name=f"Owner {marker}",
        tenant_id=tenant_id,
    )
    db.add(user)
    db.flush()

    contact = Contact(
        tenant_id=tenant_id, name=f"Buyer {marker}", phone=f"+9190000000{tenant_id}", owner_id=user.id
    )
    db.add(contact)
    db.flush()

    invoice = Invoice(
        tenant_id=tenant_id,
        contact_id=contact.id,
        total_amount=10,
        currency="INR",
        status="draft",
    )
    db.add(invoice)
    db.flush()
    db.add(
        InvoiceItem(
            tenant_id=tenant_id,
            invoice_id=invoice.id,
            description=f"line {marker}",
            quantity=1,
            unit_price=10,
        )
    )

    quote = Quote(tenant_id=tenant_id, number=f"Q/{tenant_id}/{marker}", status="draft")
    db.add(quote)
    db.flush()
    db.add(
        QuoteItem(
            tenant_id=tenant_id, quote_id=quote.id, description=f"quote line {marker}", unit_price=10
        )
    )

    schedule = InvoiceSchedule(
        tenant_id=tenant_id,
        name=f"schedule {marker}",
        contact_id=contact.id,
        frequency="monthly",
        start_on=__import__("datetime").date(2026, 12, 1),
        next_run_on=__import__("datetime").date(2026, 12, 1),
    )
    db.add(schedule)
    db.flush()
    db.add(
        InvoiceScheduleItem(
            tenant_id=tenant_id, schedule_id=schedule.id, description=f"schedule line {marker}", unit_price=10
        )
    )

    job = BulkJob(tenant_id=tenant_id, name=f"job {marker}", channel="whatsapp", template_name="t")
    db.add(job)
    db.flush()
    db.add(
        BulkMessage(
            tenant_id=tenant_id, job_id=job.id, to_number=f"+9190000000{tenant_id}", status="pending"
        )
    )

    message = ChatMessage(
        tenant_id=tenant_id,
        conversation_id=None,
        message_id=f"wamid.rls.{tenant_id}.{marker}",
        from_number=f"+9190000000{tenant_id}",
        text=f"message {marker}",
    )
    db.add(message)
    db.flush()
    db.add(ReplySuggestion(tenant_id=tenant_id, message_id=message.id, suggestion=f"reply {marker}", rank=1))


@pytest.mark.parametrize("table", sorted(CHILD_TABLES))
def test_a_direct_query_cannot_read_another_tenants_child_rows(
    db_session, test_user, rls_role, table
):
    """
    A direct SELECT on the child table, as the app role, under one tenant.

    The parent is scoped correctly in every case, so a test that joined through it
    would pass without any policy on the child. This one does not join.
    """
    _set_tenant(db_session, TENANT_BYPASS)
    _seed_child_rows(db_session, 1, "a")
    _seed_child_rows(db_session, 2, "b")
    db_session.commit()

    _set_tenant(db_session, 1)
    rows = db_session.execute(text(f"SELECT tenant_id FROM {table}")).fetchall()
    assert rows, f"the seed wrote nothing to {table}"
    assert {row[0] for row in rows} == {1}, f"{table} showed another tenant's rows"

    # A session that never resolved a tenant sees nothing at all, not everything.
    _set_tenant(db_session, "")
    assert db_session.execute(text(f"SELECT tenant_id FROM {table}")).fetchall() == []

    # And cross-tenant work, which says so out loud, still sees both.
    _set_tenant(db_session, TENANT_BYPASS)
    assert len(db_session.execute(text(f"SELECT tenant_id FROM {table}")).fetchall()) >= 2


# =============================================================================
# The background jobs, with the policies on
# =============================================================================
#
# A policy that blinds a worker is worse than the gap it closes. The campaign
# sender and the retention prune are handed no tenant: they read across all of
# them and declare the bypass on their own session. These run the real work with
# the policies enabled, as a role the policies bind, and assert the row was read
# and the job happened. A test that only checked the policy exists would pass
# while the sender quietly saw nothing.
#
# The work runs on its own connection, because the test session's transaction
# rolls back: a row it wrote is invisible to a worker's separate connection, and
# a role it created does not exist there at all.


@contextlib.contextmanager
def _worker_under_policy():
    """
    A connection shaped like a Celery worker's, under the policies.

    The policies are applied for real, so the role switch below matters: the
    test database user owns the tables and Postgres lets an owner past row level
    security. Everything is undone on the way out, including the role, so the
    rest of the suite keeps running without either.
    """
    from sqlalchemy.pool import NullPool

    from app.core.config import settings
    from app.database import CROSS_TENANT_SESSION, set_tenant_context

    # A connection of its own, thrown away afterwards. On a pooled connection
    # SET ROLE outlives the transaction, so a session handed back to the pool
    # could carry the restricted role into the next test and fail it with a
    # permission error that has nothing to do with what that test is checking.
    engine = sa.create_engine(settings.DATABASE_URL, poolclass=NullPool)
    # The app arms the tenant setting from a listener on its own session class,
    # so this session gets the same listener rather than a hand-rolled copy.
    SessionClass = sessionmaker(bind=engine)
    sa.event.listen(SessionClass, "after_begin", set_tenant_context)
    session = SessionClass()
    # Seeding happens on this connection too, as the owner, and a forced policy
    # applies to the owner: the bypass is what makes the setup rows writable.
    session.info[CROSS_TENANT_SESSION] = True
    try:
        session.execute(
            text(
                "DO $$ BEGIN CREATE ROLE rls_test_role NOLOGIN; "
                "EXCEPTION WHEN duplicate_object THEN NULL; END $$"
            )
        )
        session.execute(text("GRANT USAGE ON SCHEMA public TO rls_test_role"))
        session.execute(
            text("GRANT SELECT, INSERT, UPDATE, DELETE ON ALL TABLES IN SCHEMA public TO rls_test_role")
        )
        session.execute(text("GRANT USAGE, SELECT ON ALL SEQUENCES IN SCHEMA public TO rls_test_role"))
        apply_tenant_rls(session.connection(), Base.metadata)
        session.commit()

        # The caller seeds here, while this is still the owner.
        yield session, lambda: session.execute(text("SET ROLE rls_test_role"))
    finally:
        try:
            session.rollback()
            session.execute(text("RESET ROLE"))
            # Back to the state a fresh `alembic upgrade head` leaves: policies
            # present on every tenant table. Dropping them instead left the rest
            # of the suite running against a database the migrations do not
            # produce, and the migration guard failed on it.
            apply_tenant_rls(session.connection(), Base.metadata)
            session.execute(text("DROP OWNED BY rls_test_role"))
            session.execute(text("DROP ROLE rls_test_role"))
            session.commit()
        except Exception:  # noqa: BLE001 - cleanup must never mask a result
            session.rollback()
        session.close()
        engine.dispose()


def _read_back(job_id: int) -> str:
    from sqlalchemy.pool import NullPool

    from app.core.config import settings
    from app.database import CROSS_TENANT_SESSION, set_tenant_context

    # A connection of its own, thrown away afterwards. On a pooled connection
    # SET ROLE outlives the transaction, so a session handed back to the pool
    # could carry the restricted role into the next test and fail it with a
    # permission error that has nothing to do with what that test is checking.
    engine = sa.create_engine(settings.DATABASE_URL, poolclass=NullPool)
    # The app arms the tenant setting from a listener on its own session class,
    # so this session gets the same listener rather than a hand-rolled copy.
    SessionClass = sessionmaker(bind=engine)
    sa.event.listen(SessionClass, "after_begin", set_tenant_context)
    session = SessionClass()
    session.info[CROSS_TENANT_SESSION] = True
    try:
        from app.models.bulk import BulkMessage

        return session.query(BulkMessage).filter(BulkMessage.job_id == job_id).one().status
    finally:
        session.close()


def test_the_campaign_sender_reads_and_sends_with_the_policy_on(monkeypatch):
    from app.models.bulk import BulkJob, BulkMessage
    from app.models.crm import Contact
    from app.models.tenant import Tenant
    from app.models.auth import User
    from app.services.consent_service import ConsentService
    from app.tasks import whatsapp_tasks
    import app.services.bulk_service as bulk_module

    phone = "+919700000001"
    with _worker_under_policy() as (db, become_worker):
        tenant = Tenant(name="Sender Workspace", wa_phone_number_id="PNIDRLS0001", wa_access_token="t")
        db.add(tenant)
        db.flush()
        owner = User(
            email=f"sender_{tenant.id}@example.com",
            hashed_password="x",
            name="Sender Owner",
            tenant_id=tenant.id,
        )
        db.add(owner)
        db.flush()
        buyer = Contact(tenant_id=tenant.id, name="Consented Buyer", phone=phone, owner_id=owner.id)
        db.add(buyer)
        db.flush()
        ConsentService(db).record(
            tenant.id,
            buyer.id,
            "whatsapp",
            "marketing",
            "granted",
            basis="explicit",
            source="in_person",
            wording="Yes, message me offers on WhatsApp.",
            actor_id=owner.id,
        )
        job = BulkJob(tenant_id=tenant.id, template_name="offer", language_code="en_US")
        db.add(job)
        db.flush()
        db.add(BulkMessage(tenant_id=tenant.id, job_id=job.id, to_number=phone, status="pending"))
        db.commit()
        job_id = job.id

        sent = []
        monkeypatch.setattr(
            bulk_module.whatsapp_client,
            "send_template_sync",
            lambda **kwargs: (
                sent.append(kwargs["to_number"]),
                {"messages": [{"id": "wamid.rls"}]},
            )[1],
        )

        become_worker()
        monkeypatch.setattr(whatsapp_tasks, "worker_session", lambda: db)
        whatsapp_tasks.process_bulk_whatsapp_job(job_id)

    assert sent == [phone], "the sender could not read its own message under the policy"
    assert _read_back(job_id) == "sent"


def test_the_retention_prune_reads_suggestions_with_the_policy_on():
    from datetime import datetime, timedelta, timezone

    from app.models.chat import ChatMessage
    from app.models.extensions import ReplySuggestion
    from app.models.tenant import Tenant
    from app.tasks.retention_tasks import prune_workspace

    import uuid

    old = datetime.now(timezone.utc) - timedelta(days=30)
    fresh = datetime.now(timezone.utc) - timedelta(days=1)
    run_id = uuid.uuid4().hex[:8]
    seeded = {}

    with _worker_under_policy() as (db, become_worker):
        mine = Tenant(name="Mine", message_retention_days=7)
        theirs = Tenant(name="Theirs", message_retention_days=7)
        db.add_all([mine, theirs])
        db.flush()

        for label, tenant_id, when in (
            ("mine_old", mine.id, old),
            ("mine_new", mine.id, fresh),
            ("theirs_old", theirs.id, old),
        ):
            message = ChatMessage(
                tenant_id=tenant_id,
                message_id=f"wamid.rls.{run_id}.{label}",
                from_number="+919700000009",
                text=label,
                created_at=when,
            )
            db.add(message)
            db.flush()
            suggestion = ReplySuggestion(
                tenant_id=tenant_id, message_id=message.id, suggestion=f"reply {label}", rank=1
            )
            db.add(suggestion)
            db.flush()
            seeded[label] = suggestion.id
        db.commit()

        become_worker()
        removed = prune_workspace(db, db.get(Tenant, mine.id))
        remaining = {row[0] for row in db.query(ReplySuggestion.id).all()}

        # These rows were committed for real, on the worker's own connection, so
        # they outlive the test: left behind, the next run's seed collides on the
        # message id. Undo what the prune deliberately kept.
        mine_id, theirs_id = mine.id, theirs.id
        # Plain deletes, in child-to-parent order, on this session: an ORM
        # delete here ran after the role switch and left the tenants behind, and
        # a workspace still carrying a retention window changes what every later
        # prune counts.
        for statement in (
            "DELETE FROM reply_suggestions WHERE tenant_id IN :ids",
            "DELETE FROM chat_messages WHERE tenant_id IN :ids",
            "DELETE FROM tenants WHERE id IN :ids",
        ):
            db.execute(
                text(statement).bindparams(sa.bindparam("ids", expanding=True)),
                {"ids": [mine_id, theirs_id]},
            )
        db.commit()
        left = db.execute(
            text("SELECT count(*) FROM tenants WHERE id IN (:a, :b)"),
            {"a": mine_id, "b": theirs_id},
        ).scalar()
        assert left == 0, "the seed tenants outlived the test"


    assert removed["messages"] == 1, "the prune saw no messages under the policy"
    assert removed["suggestions"] == 1, "the prune saw no suggestions under the policy"
    assert seeded["mine_old"] not in remaining
    assert seeded["mine_new"] in remaining
    assert seeded["theirs_old"] in remaining, "one workspace's window erased another's history"
