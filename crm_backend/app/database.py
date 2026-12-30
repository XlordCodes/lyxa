"""
The database: the engine, the session factories, and the workspace context each session carries.

Two things are set on a request's session before it is handed out: the workspace
the caller is acting for, which row-level security enforces on every statement,
and a marker for the few lookups that have to run before a workspace is known.
The identity session exists for exactly those paths: login and registration
cannot be written under a workspace they have not found yet.
"""

# app/database.py
from sqlalchemy import create_engine, event, text
from sqlalchemy.orm import sessionmaker, declarative_base, Session
from app.core.config import settings
from app.core.context import get_tenant_id, get_user_id
from app.core.rls import TENANT_BYPASS

# Load database URL from centralized settings
DATABASE_URL = settings.DATABASE_URL


def ssl_connect_args() -> dict:
    """
    The TLS arguments for this database connection, from settings.

    Kept in one place so the API engine and any other engine built from the same
    settings cannot disagree about how the connection is protected. Nothing is
    passed when the settings are unset, which leaves the driver on its default
    rather than silently changing how an existing deployment connects.
    """
    args: dict = {}
    if settings.DATABASE_SSLMODE:
        args["sslmode"] = settings.DATABASE_SSLMODE
    if settings.DATABASE_SSLROOTCERT:
        args["sslrootcert"] = settings.DATABASE_SSLROOTCERT
    return args


# Configure connection pooling
engine = create_engine(
    DATABASE_URL, 
    echo=False, 
    future=True,
    connect_args=ssl_connect_args(),
    pool_size=settings.DB_POOL_SIZE,
    max_overflow=settings.DB_MAX_OVERFLOW,
    pool_timeout=30,
    pool_recycle=1800,
    pool_pre_ping=True  # Production Fix: Auto-reconnect if DB closes connection
)

# Create a configured "Session" class
SessionLocal = sessionmaker(autocommit=False, autoflush=False, bind=engine)

# The console's own engine. Separate on purpose: the owner routes read across
# workspaces, and giving them their own pool means the app's normal session can
# never be the one that did it. A deployment that points OWNER_DATABASE_URL at a
# different role gets a genuinely separate identity; one that does not still gets
# a separate pool and a separate session, which is what keeps the two paths from
# sharing a transaction.
owner_engine = create_engine(
    settings.OWNER_DATABASE_URL or DATABASE_URL,
    echo=False,
    future=True,
    connect_args=ssl_connect_args(),
    pool_size=2,
    max_overflow=2,
    pool_timeout=30,
    pool_recycle=1800,
    pool_pre_ping=True,
)

OwnerSessionLocal = sessionmaker(autocommit=False, autoflush=False, bind=owner_engine)


def _set_owner_context(session, transaction, connection) -> None:
    """
    The console's session runs with the tenant policy switched off, by name.

    It is a separate listener on a separate session factory, not a flag the app's
    session can set: the bypass belongs to this connection and nothing else. The
    policies read ``app.current_tenant = 'bypass'`` as "every tenant", which is
    exactly what the console needs and exactly what a request must never get.
    """
    _write_tenant_setting(connection, TENANT_BYPASS)


event.listen(OwnerSessionLocal, "after_begin", _set_owner_context)

# Create a Base class for our models to inherit from
Base = declarative_base()

# Session flag for work that legitimately spans tenants: Celery tasks, seeders
# and the bearer-token lookup. Everything else is confined to one tenant.
CROSS_TENANT_SESSION = "cross_tenant_session"


def tenant_setting_for(session: Session) -> str:
    """
    The value ``app.current_tenant`` should carry for this session.

    Three cases, and only three: the tenant the caller resolved, the explicit
    bypass that cross-tenant work declares, or the empty string. Empty is not a
    fourth way of saying "everything": the policy matches nothing, so a session
    that never resolved a tenant reads and writes no rows instead of all of them.
    """
    tenant_id = get_tenant_id()
    if tenant_id is not None:
        return str(tenant_id)
    if session.info.get(CROSS_TENANT_SESSION):
        return TENANT_BYPASS
    return ""


def _write_tenant_setting(connection, value: str) -> None:
    """
    Set app.current_tenant and app.current_user_id for the current transaction.

    LOCAL, so both end with the transaction. The user id is what the money
    history trigger records as "who": a trigger cannot see the request, so the
    actor has to travel with the transaction like the tenant does.
    """
    connection.execute(
        text("SELECT set_config('app.current_tenant', :value, true)"),
        {"value": value},
    )
    actor = get_user_id()
    connection.execute(
        text("SELECT set_config('app.current_user_id', :value, true)"),
        {"value": "" if actor is None else str(actor)},
    )


def set_tenant_context(session: Session, transaction, connection) -> None:
    """
    Injects the current tenant_id into the PostgreSQL session context
    whenever a new transaction begins.

    This command: SET LOCAL app.current_tenant = '123';
    allows the RLS policies (see app/core/rls.py) to filter data automatically.

    The setting is transaction-local: a pooled connection handed to the next
    request starts clean instead of inheriting the previous tenant.
    """
    _write_tenant_setting(connection, tenant_setting_for(session))


event.listen(SessionLocal, "after_begin", set_tenant_context)


def apply_tenant_context(session: Session) -> None:
    """
    Re-apply the tenant to the transaction that is already open.

    ``after_begin`` fires once, on the first statement of a transaction. A
    request that has to read a row before it knows the tenant (the bearer-token
    lookup) therefore needs to set the tenant afterwards, on the same
    transaction, or the rest of the request runs under the wrong one.
    """
    _write_tenant_setting(session.connection(), tenant_setting_for(session))


def set_identity_lookup_mode(session: Session) -> None:
    """
    Allow the open transaction to read across tenants.

    Only for resolving who the caller is. The user table is keyed by a globally
    unique email and the tenant is what the lookup is trying to find, so the
    identity query cannot be tenant-scoped. Callers must apply the tenant they
    found (``apply_tenant_context``) before running anything else.
    """
    _write_tenant_setting(session.connection(), TENANT_BYPASS)


def worker_session() -> Session:
    """
    A session for work that crosses tenants by nature: Celery tasks that are
    handed a job id and nothing else, seeders, scheduled sweeps.

    The permission is per session and explicit, so a request can never inherit
    it by accident.
    """
    session = SessionLocal()
    session.info[CROSS_TENANT_SESSION] = True
    return session


def get_owner_db():
    """
    The console's session: cross-tenant by construction, on its own engine.

    Only the owner routes depend on this. The session is marked cross-tenant so
    the RLS policies let it read every workspace, and it is bound to
    ``owner_engine`` rather than the app's engine, so no normal request can end up
    holding it. Closing it returns the connection to its own pool.
    """
    session = OwnerSessionLocal()
    session.info[CROSS_TENANT_SESSION] = True
    try:
        yield session
    finally:
        session.close()


def get_db():
    """
    The request's session. Closed at the end of the request, WITHOUT a commit.

    Anything written after the last commit in a request is rolled back when the
    request ends. That is why an audit row written after a repo call that commits
    inside itself never reached the table, why the export guard's record was
    never written at all, and why the rule is: the service owns the transaction
    and commits after the row it wrote. Repos flush. A writer with no service
    above it commits itself.
    """
    db = SessionLocal()
    try:
        yield db
    finally:
        db.close()


def get_identity_db():
    """
    Request dependency for the endpoints that have to find a user before a
    tenant is known: login and registration.

    Registration also provisions a brand new workspace, which no existing tenant
    could be allowed to write.
    """
    db = worker_session()
    try:
        yield db
    finally:
        db.close()
