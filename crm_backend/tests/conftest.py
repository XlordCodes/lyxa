import pytest
import pytest_asyncio
import uuid
import asyncio
import os
import re
from dotenv import load_dotenv
from unittest.mock import MagicMock
from datetime import timedelta

# 1. Force load .env
load_dotenv()

# 2. Override Redis configuration for local testing BEFORE importing app modules
# This prevents connection errors when running tests on Windows (where Redis hostname "redis" doesn't resolve)
os.environ["REDIS_HOST"] = "localhost"

# The suite connects as the database owner, which is a superuser on the CI
# service, and it has to: fixtures create workspaces, users and every other
# tenant's rows directly. So the startup refusal is switched off here and tested
# on its own in tests/integration/test_db_role_safety.py, and the isolation the
# refusal protects is tested against the application role in
# tests/integration/test_rls_against_the_app_role.py.
os.environ.setdefault("ENFORCE_DB_ROLE_SAFETY", "false")
# A test run has no mounted volume, and the startup check refuses one on purpose.
os.environ.setdefault("FILE_STORAGE_ALLOW_UNMOUNTED", "true")
# The suite runs in development posture, and says so rather than relying on a
# default. Production became the default in the settings, so a suite that left
# this unset would be testing a production build - docs off, metrics behind a
# token, the ops limits report refusing - and every test that wanted a dev
# convenience would fail for a reason that is not its own. The production
# posture has its own tests, and they set this explicitly.
os.environ.setdefault("ENVIRONMENT", "development")

# ---------------------------------------------------------------------------
# One database per run
#
# Two pytest runs sharing one database deadlocked each other twice in an hour:
# the migration test holds an AccessExclusiveLock while another run's tests read
# the same tables, and the run that loses reports failures that have nothing to
# do with its own code. So a run provisions its own database, named with its own
# process id and a timestamp, migrates it, gives it the application role, and
# drops it when it exits - including when it fails or is interrupted.
#
# This has to happen before any app module is imported, because the engine is
# built from DATABASE_URL at import time.
# ---------------------------------------------------------------------------

_PROVISIONED_DB = None


def _provision_own_database() -> None:
    """Point DATABASE_URL at a database this process owns, and build it."""
    global _PROVISIONED_DB
    base_url = os.environ.get("DATABASE_URL", "")
    if not base_url or os.environ.get("TEST_DB_PER_RUN", "1") == "0":
        return
    if os.environ.get("TEST_DB_ALREADY_OWNED") == "1":
        return

    from urllib.parse import urlsplit, urlunsplit

    from sqlalchemy import create_engine as _create_engine, text as _text

    parts = urlsplit(base_url)
    base_name = (parts.path or "/crm_test").lstrip("/")
    name = f"{base_name}_r{os.getpid()}_{int(time.time())}"

    admin = _create_engine(urlunsplit(parts._replace(path="/postgres")), isolation_level="AUTOCOMMIT")
    try:
        with admin.connect() as conn:
            conn.execute(_text(f'CREATE DATABASE "{name}"'))
    except Exception as exc:  # noqa: BLE001 - a run that cannot own a database says so
        print(f"\n[test setup] could not create {name}: {exc}. "
              "Running against the database in DATABASE_URL instead.")
        admin.dispose()
        return
    admin.dispose()

    own_url = urlunsplit(parts._replace(path="/" + name))
    os.environ["DATABASE_URL"] = own_url
    _PROVISIONED_DB = (name, parts, own_url)

    from alembic import command
    from alembic.config import Config as AlembicConfig

    cfg = AlembicConfig(str(Path(__file__).resolve().parents[1] / "alembic.ini"))
    cfg.set_main_option("script_location", str(Path(__file__).resolve().parents[1] / "alembic"))
    cfg.set_main_option("sqlalchemy.url", own_url)
    command.upgrade(cfg, "head")

    # The RLS tests connect as the application role, which has to exist in this
    # database too or those tests skip and the isolation they prove goes untested.
    app_user = os.environ.get("APP_DB_USER", "crm_app")
    app_pass = os.environ.get("APP_DB_PASSWORD", "crm_app_ci_password")
    script = Path(__file__).resolve().parents[1] / "ops" / "init-app-role.sh"
    if script.exists():
        import subprocess

        env = {
            **os.environ,
            "DATABASE_URL": own_url,
            "APP_DB_USER": app_user,
            "APP_DB_PASSWORD": app_pass,
            "POSTGRES_DB": name,
            # The script reads POSTGRES_USER with set -u, so without it the run
            # dies on an unbound variable, the grants are never applied, and the
            # next test to connect as the app role fails with "permission denied
            # for table users" - which reads as a missing grant rather than a
            # setup script that never ran. The CI job set this only on its own
            # init step, not for pytest, which is how it went unnoticed.
            "POSTGRES_USER": os.environ.get("POSTGRES_USER", "postgres"),
            # psql reads these, not DATABASE_URL, and without them the script
            # connected somewhere else and its grants silently did nothing.
            "PGUSER": os.environ.get("POSTGRES_USER", "postgres"),
            "PGDATABASE": name,
            "PGHOST": _socket_dir(parts),
        }
        if parts.port:
            env["PGPORT"] = str(parts.port)
        if parts.password:
            env["PGPASSWORD"] = parts.password
        done = subprocess.run(
            ["bash", str(script)], env=env, check=False, capture_output=True, text=True
        )
        if done.returncode != 0:
            print(
                "\n[test setup] the application role could not be created in "
                f"{name}, so the row-level-security tests cannot run:\n{done.stderr[-800:]}"
            )
    rls = urlunsplit(parts._replace(netloc=_with_credentials(parts.netloc, app_user, app_pass), path="/" + name))
    # Set, not setdefault: the app-role tests must connect to the database this
    # run owns. Leaving the base URL in place pointed them at another database,
    # where the rows they had just seeded did not exist, and the failure read as
    # "permission denied" when it was "wrong database".
    os.environ["RLS_APP_DATABASE_URL"] = rls
    print(f"\n[test setup] this run owns {name}")


def _socket_dir(parts) -> str:
    """
    Where psql should connect.

    A URL like postgresql://postgres@/crm_test?host=/tmp puts the socket
    directory in the query string, not in the netloc - and the netloc there is
    "postgres@", which as a host name is nonsense. Reading the query first is what
    makes the role script run against the database the suite is using.
    """
    from urllib.parse import parse_qs

    query = parse_qs(parts.query or "")
    if "host" in query:
        return query["host"][0]
    return parts.hostname or "/tmp"


def _with_credentials(netloc: str, user: str, password: str) -> str:
    host = netloc.rsplit("@", 1)[-1]
    return f"{user}:{password}@{host}"


def _drop_own_database() -> None:
    global _PROVISIONED_DB
    if not _PROVISIONED_DB:
        return
    name, parts, _ = _PROVISIONED_DB
    _PROVISIONED_DB = None
    from urllib.parse import urlunsplit

    from sqlalchemy import create_engine as _create_engine, text as _text

    admin = _create_engine(urlunsplit(parts._replace(path="/postgres")), isolation_level="AUTOCOMMIT")
    try:
        with admin.connect() as conn:
            conn.execute(_text(
                "SELECT pg_terminate_backend(pid) FROM pg_stat_activity "
                "WHERE datname = :name AND pid <> pg_backend_pid()"
            ), {"name": name})
            conn.execute(_text(f'DROP DATABASE IF EXISTS "{name}"'))
    except Exception as exc:  # noqa: BLE001
        print(f"\n[test setup] could not drop {name}: {exc}")
    finally:
        admin.dispose()


import atexit
import time
from pathlib import Path

_provision_own_database()
atexit.register(_drop_own_database)

from httpx import AsyncClient, ASGITransport
from sqlalchemy import create_engine, inspect as sa_inspect, text
from sqlalchemy.orm import sessionmaker, Session

# Rename to avoid collision with 'app' module
from app.main import app as fastapi_app
from app.database import Base, CROSS_TENANT_SESSION, get_db, get_identity_db
from app.core.config import settings

# Import Authentication Utils for fixtures
from app.authentication.hashing import hash_password
from app.authentication.router import create_access_token
from app.models import User

# --- Database Setup ---
if "sqlite" in settings.DATABASE_URL:
    print(f"WARNING: Tests are running against SQLite: {settings.DATABASE_URL}")
else:
    print(f"INFO: Tests are running against PostgreSQL: {settings.DATABASE_URL}")

# Pool size 1 is critical for tests
# pool_pre_ping: the pool holds exactly one connection, and a test that leaves it
# broken (a background thread still inside a query when the fixture closes it, a
# statement that killed the backend) hands that dead connection to the next test.
# The next test then fails during *setup*, in begin_nested(), with a driver error
# that has nothing to do with what it was testing. Pre-ping costs one round trip
# per test and replaces a dead connection instead of reusing it.
engine = create_engine(settings.DATABASE_URL, pool_size=1, max_overflow=0, pool_pre_ping=True)
TestingSessionLocal = sessionmaker(autocommit=False, autoflush=False, bind=engine)

@pytest.fixture(scope="session")
def probe_role():
    """
    A throwaway role the row-level-security tests can SET ROLE to.

    Roles are cluster objects, so a fixed name collides between two runs on the
    same cluster: "role rls_test_role already exists", and the run that lost
    failed for a reason that had nothing to do with its code. The name carries
    this process id, and the role is dropped when the session ends.
    """
    from sqlalchemy import create_engine as _create_engine, text as _text

    name = f"rls_probe_{os.getpid()}"
    url = os.environ["DATABASE_URL"]
    engine = _create_engine(url, isolation_level="AUTOCOMMIT")
    with engine.connect() as conn:
        conn.execute(_text(f'DROP ROLE IF EXISTS "{name}"'))
        conn.execute(_text(f'CREATE ROLE "{name}" NOLOGIN'))
        conn.execute(_text(f'GRANT USAGE ON SCHEMA public TO "{name}"'))
        conn.execute(
            _text(f'GRANT SELECT, INSERT, UPDATE, DELETE ON ALL TABLES IN SCHEMA public TO "{name}"')
        )
        conn.execute(_text(f'GRANT USAGE, SELECT ON ALL SEQUENCES IN SCHEMA public TO "{name}"'))
    try:
        yield name
    finally:
        try:
            with engine.connect() as conn:
                conn.execute(_text(f'DROP OWNED BY "{name}"'))
                conn.execute(_text(f'DROP ROLE IF EXISTS "{name}"'))
        except Exception:  # noqa: BLE001 - a leftover role must not fail the run
            pass
        engine.dispose()


@pytest.fixture(scope="session", autouse=True)
def override_redis_config():
    """
    Override Redis configuration for local testing.
    
    Problem: Docker Compose uses hostname "redis", but on Windows localhost,
    this hostname doesn't resolve, causing connection errors (Error 11001).
    
    Solution: Force Redis to use "localhost" for tests since port 6379 is exposed.
    This runs at module import time (via os.environ above) and this fixture
    confirms the override was applied.
    """
    print(f"INFO: Redis configuration overridden for tests - Host: {settings.REDIS_HOST}, Port: {settings.REDIS_PORT}")
    yield

@pytest.fixture(autouse=True)
def clear_public_rate_limits():
    """
    Start every test with an empty public rate-limit budget.

    The public routes count in Redis by caller and by hour, and every test here
    calls from the same client address. Without this, the tenth test inherits
    the ninth one's spend and gets a 429 that has nothing to do with what it is
    testing. That is exactly how the reset routes went green on a machine with
    no Redis (nothing is counted, so nothing refuses) and red in CI, where the
    counter is real.
    """
    import redis as sync_redis

    from app.core.cache import redis_kwargs
    from app.services.public_rate_limit import KEY_PREFIX

    def _clear() -> None:
        try:
            client = sync_redis.Redis(**redis_kwargs(), decode_responses=True)
            keys = client.keys(f"{KEY_PREFIX}:*")
            if keys:
                client.delete(*keys)
            client.close()
        except Exception:  # noqa: BLE001 - no Redis means no counters to clear
            return

    _clear()
    yield
    _clear()


@pytest.fixture(scope="session", autouse=True)
def setup_test_database():
    """
    The schema comes from `alembic upgrade head`, not from the models.

    CI builds a database from the migrations and runs this suite against it, so
    a revision that cannot build a fresh schema fails the build. Dropping and
    re-creating from Base.metadata here is what hid that: the suite always had
    a schema, no matter what the migrations said.
    """
    inspector = sa_inspect(engine)
    if not inspector.has_table("users"):
        raise RuntimeError(
            "The test database has no schema. Run `alembic upgrade head` against "
            f"{settings.DATABASE_URL} before running the suite."
        )
    yield

class TestSession(Session):
    """
    A wrapper around the standard SQLAlchemy Session that uses nested transactions (savepoints)
    to isolate service-level commits and rollbacks from the outer test transaction.
    
    Key Strategy:
    - The outer transaction (managed by the fixture) wraps the entire test
    - Each service commit/rollback operates on a SAVEPOINT, not the outer transaction
    - This allows services to use explicit transaction control without affecting test isolation
    """
    def __init__(self, **kwargs):
        super().__init__(**kwargs)
        self._savepoint = None

    def commit(self):
        """
        Intercepts commit() to work on savepoints instead of the outer transaction.
        
        Flow:
        1. Flush changes to make them visible within the transaction
        2. Commit the current savepoint (makes changes durable within the outer transaction)
        3. Start a new savepoint for the next operation
        """
        # Flush to ensure all pending changes are written
        self.flush()
        
        # If we have an active savepoint, commit it
        if self._savepoint is not None:
            self._savepoint.commit()
            self._savepoint = None
        
        # Expire all objects to force fresh reads
        self.expire_all()
        
        # Start a new savepoint for the next operation
        self._savepoint = self.begin_nested()

    def rollback(self):
        """
        Intercepts rollback() to only rollback the current savepoint.
        
        Flow:
        1. Rollback the current savepoint (undoes changes since last savepoint)
        2. Start a new savepoint for the next operation
        
        CRITICAL: This does NOT rollback the outer transaction, preserving test setup data.
        """
        # If we have an active savepoint, rollback to it
        if self._savepoint is not None:
            self._savepoint.rollback()
            self._savepoint = None
        
        # Start a new savepoint for the next operation
        self._savepoint = self.begin_nested()

    def close(self):
        """
        Clean up savepoint state before closing.
        """
        if self._savepoint is not None:
            self._savepoint = None
        super().close()

@pytest.fixture(scope="function")
def db_session(setup_test_database):
    """
    Creates a fresh database session for a test using the TestSession wrapper.
    
    Architecture:
    1. Opens a connection to the database
    2. Starts an outer transaction (this wraps the entire test)
    3. Creates a TestSession bound to this connection
    4. The TestSession automatically manages savepoints for service-level transactions
    5. After the test, rolls back the outer transaction (cleanup)
    """
    connection = engine.connect()
    transaction = connection.begin()
    
    # Use our custom TestSession class
    session = TestSession(bind=connection)
    
    # Initialize the first savepoint
    session._savepoint = session.begin_nested()

    yield session

    # Teardown: Close session and rollback the outer transaction
    session.close()
    if transaction.is_active:
        transaction.rollback()
    connection.close()

async def solve_signup_captcha(client) -> dict:
    """
    Ask for a signup challenge and answer it, the way the register screen does.

    Signup carries a captcha now. A test that is not about the captcha should not
    have to do arithmetic in the middle of its setup, so the client fixture below
    answers the question for it. The real path still runs: the challenge is issued
    by the route, stored by the service, and verified by the route. What is done
    for the test is the sum, and only the sum - the tests in
    tests/integration/test_signup_asks_a_human.py send their own answers, wrong
    ones included, and one drives the route with no captcha at all.
    """
    challenge = (await client.get("/v1/api/auth/captcha")).json()
    numbers = [int(part) for part in re.findall(r"\d+", challenge["question"])]
    return {"captcha_id": challenge["id"], "captcha_answer": str(sum(numbers))}


class _SignupSolvingClient:
    """
    The test client, with one habit: a signup gets its challenge answered.

    Wrapping the client rather than editing two dozen tests keeps one rule in one
    place. Fields the caller already set are left alone, so a test can send a
    wrong answer and be refused.
    """

    SIGNUP = "/v1/api/auth/register"

    def __init__(self, client):
        self._client = client

    def __getattr__(self, name):
        return getattr(self._client, name)

    async def post(self, url, **kwargs):
        if str(url).endswith(self.SIGNUP) and isinstance(kwargs.get("json"), dict):
            body = dict(kwargs["json"])
            if "captcha_id" not in body and "captcha_answer" not in body:
                body.update(await solve_signup_captcha(self._client))
            kwargs["json"] = body
        return await self._client.post(url, **kwargs)

    async def request(self, method, url, **kwargs):
        return await self._client.request(method, url, **kwargs)


@pytest_asyncio.fixture(scope="function")
async def client(db_session):
    def override_get_db():
        yield db_session

    # Login and registration resolve a user (and create a workspace) before any
    # tenant is known, so they use their own session. Point it at the test
    # session too, or they would talk to the real database.
    fastapi_app.dependency_overrides[get_db] = override_get_db
    fastapi_app.dependency_overrides[get_identity_db] = override_get_db

    async with AsyncClient(transport=ASGITransport(app=fastapi_app), base_url="http://test", timeout=10.0) as ac:
        yield _SignupSolvingClient(ac)
    
    fastapi_app.dependency_overrides.clear()

@pytest_asyncio.fixture(scope="function")
async def committing_client():
    """
    A client whose session really commits, so a commit can be observed.

    Every other test shares one transaction with the app under test, which is
    what makes them fast and isolated - and what makes them unable to tell a
    committed row from a flushed one. With the commit removed from
    export_guard.record the export test still passed, because the row was sitting
    in the same transaction the assertion was reading from.

    This one gives the app its own connection with ordinary commit semantics.
    Read back through `fresh_session` afterwards: a second connection sees only
    what was actually committed.
    """
    from sqlalchemy.orm import sessionmaker

    # Its own pool: the suite's engine allows a single connection, which the
    # test's own session holds for the whole test.
    commit_engine = create_engine(settings.DATABASE_URL, pool_size=2, max_overflow=0)
    Session = sessionmaker(bind=commit_engine, autoflush=False, autocommit=False)
    session = Session()

    # The workspaces that exist before this test. Anything created above this id
    # belongs to this test, and its rows have to be removed afterwards: this
    # session commits for real, so the transaction the rest of the suite rolls back
    # is not covering them. Left behind, they are the rows a later test in the same
    # slice reads when it queries across tenants - which is how a test passes alone
    # and fails in the gate.
    high_water = _highest_workspace_id(session)

    def override_get_db():
        yield session

    fastapi_app.dependency_overrides[get_db] = override_get_db
    fastapi_app.dependency_overrides[get_identity_db] = override_get_db
    try:
        async with AsyncClient(
            transport=ASGITransport(app=fastapi_app), base_url="http://test", timeout=10.0
        ) as ac:
            yield ac, session
    finally:
        fastapi_app.dependency_overrides.clear()
        _remove_what_this_test_committed(session, high_water)
        session.close()
        commit_engine.dispose()


def _highest_workspace_id(session: Session) -> int:
    """The last workspace that existed before a test, so cleanup can name its own."""
    try:
        return session.execute(text("SELECT coalesce(max(id), 0) FROM tenants")).scalar_one()
    except Exception:  # noqa: BLE001 - a session that cannot answer means nothing to clean
        return -1


def _remove_what_this_test_committed(session: Session, high_water: int) -> None:
    """
    Delete the rows a committing test left behind, workspace by workspace.

    Every table with a tenant_id gets its rows for the workspaces this test made,
    deleted with foreign-key checks off so the order does not matter, and the
    workspaces themselves go last. What it does not catch is a committing test that
    writes into a workspace that already existed: that row is indistinguishable
    from one an earlier test rolled back, so the test that reads across tenants has
    to scope itself to what it made, and this is the half that keeps the common
    case clean.
    """
    try:
        session.rollback()
        if high_water < 0:
            return
        tables = [
            row[0]
            for row in session.execute(
                text(
                    "SELECT table_name FROM information_schema.columns "
                    "WHERE table_schema = 'public' AND column_name = 'tenant_id'"
                )
            )
        ]
        if not tables:
            return
        session.execute(text("SET session_replication_role = replica"))
        for table in tables:
            session.execute(
                text(f'DELETE FROM "{table}" WHERE tenant_id > :high_water'),
                {"high_water": high_water},
            )
        session.execute(text("DELETE FROM tenants WHERE id > :high_water"), {"high_water": high_water})
        session.execute(text("SET session_replication_role = origin"))
        session.commit()
    except Exception:  # noqa: BLE001 - a cleanup that cannot run must not fail the test it follows
        session.rollback()


@pytest.fixture
def fresh_session():
    """
    A second connection to the same database, for reading back what was committed.

    Handed out as a factory so a test can open one after the write has ended and
    see exactly what another session would see.
    """
    from sqlalchemy.orm import sessionmaker

    read_engine = create_engine(settings.DATABASE_URL, pool_size=2, max_overflow=0)
    Session = sessionmaker(bind=read_engine, autoflush=False, autocommit=False)
    opened = []

    def _open():
        session = Session()
        opened.append(session)
        return session

    try:
        yield _open
    finally:
        for session in opened:
            session.close()
        read_engine.dispose()


@pytest.fixture
def resend_stub(monkeypatch):
    """
    A real HTTP server standing in for api.resend.com.

    The email client is a plain httpx POST now, so patching a client library
    would no longer test the code that runs. This serves the requests instead:
    the client builds them, sends them over a socket, and answers are scripted
    per call through `stub.responses`, a list of (status, body) pairs consumed
    in order. Every request is recorded in `stub.requests` as
    {"path", "headers", "json"}.
    """
    import json as jsonlib
    import threading
    from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

    class Stub:
        def __init__(self):
            self.requests = []
            self.responses = []
            # Seconds to stall before answering, so a test can make the client
            # time out without a fake HTTP layer.
            self.delay = 0.0

    stub = Stub()

    class Handler(BaseHTTPRequestHandler):
        def do_POST(self):
            length = int(self.headers.get("Content-Length") or 0)
            raw = self.rfile.read(length) if length else b"{}"
            stub.requests.append({
                "path": self.path,
                "headers": dict(self.headers),
                "json": jsonlib.loads(raw or b"{}"),
            })
            if stub.delay:
                import time as timelib
                timelib.sleep(stub.delay)
            status, body = stub.responses.pop(0) if stub.responses else (200, {"id": "resend-id"})
            payload = jsonlib.dumps(body).encode()
            self.send_response(status)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(payload)))
            self.end_headers()
            self.wfile.write(payload)

        def log_message(self, *args):
            pass

    server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    monkeypatch.setattr(settings, "RESEND_API_BASE_URL", f"http://127.0.0.1:{server.server_port}")
    try:
        yield stub
    finally:
        server.shutdown()
        server.server_close()


@pytest.fixture(autouse=True)
def mock_celery_tasks(monkeypatch):
    mock_email = MagicMock()
    monkeypatch.setattr("app.tasks.email_tasks.send_email_task.delay", mock_email)
    
    mock_bulk = MagicMock()
    monkeypatch.setattr("app.tasks.whatsapp_tasks.process_bulk_whatsapp_job.delay", mock_bulk)
    
    mock_ai = MagicMock()
    monkeypatch.setattr("app.tasks.ai_tasks.process_message_ai.delay", mock_ai)

    mock_event = MagicMock()
    monkeypatch.setattr("app.tasks.event_tasks.process_domain_event.delay", mock_event)

    # A file a customer sent is fetched in a worker. The webhook queues it and
    # answers; the fetch itself is exercised directly by the inbound media tests,
    # so a suite run does not reach for the provider.
    mock_media = MagicMock()
    monkeypatch.setattr("app.tasks.whatsapp_tasks.fetch_inbound_media.delay", mock_media)

    # An export job builds a file. The route only queues it; the worker is
    # exercised directly by the export job tests.
    mock_export = MagicMock()
    monkeypatch.setattr("app.tasks.export_tasks.build_export_job.delay", mock_export)

    return {
        "email": mock_email,
        "bulk": mock_bulk,
        "ai": mock_ai,
        "event": mock_event,
        "export": mock_export,
        "media": mock_media,
    }

@pytest.fixture(scope="function")
def make_workspace_user(db_session):
    """
    Create a user in a workspace, with a role.

    Every route declares a role, so a user without one is refused everywhere.
    Tests that need a second workspace (to prove cross-tenant isolation) use
    this instead of hand-building a User row, which left it role-less and
    therefore unable to reach the route under test at all.
    """
    from app.core.roles import ROLE_ADMIN, seed_workspace_roles
    from app.models.tenant import Tenant

    def _make(role: str = ROLE_ADMIN, tenant_id: int | None = None, name: str = "Test User"):
        if tenant_id is None:
            tenant = Tenant(name=f"Workspace {uuid.uuid4().hex[:6]}")
            db_session.add(tenant)
            db_session.commit()
            db_session.refresh(tenant)
            tenant_id = tenant.id

        roles = seed_workspace_roles(db_session, tenant_id)
        user = User(
            email=f"user_{uuid.uuid4().hex[:8]}@example.com",
            hashed_password=hash_password("SecurePass123!"),
            name=name,
            tenant_id=tenant_id,
            role_id=roles[role].id,
        )
        db_session.add(user)
        db_session.commit()
        db_session.refresh(user)
        return user

    return _make


#: The password every fixture user is created with, so a test that means to
#: exercise a destructive route can prove it is that user.
CONFIRM_PASSWORD = "SecurePass123!"


def confirmed(headers: dict) -> dict:
    """The same headers, plus the password the route asks for again."""
    return {**headers, "X-Confirm-Password": CONFIRM_PASSWORD}


@pytest.fixture(scope="function")
def confirm_for():
    """
    Headers for a route that asks for the password again.

    Deleting a record or moving a role needs the caller to prove it is them, so
    a test that means to exercise the route rather than the refusal sends the
    password it created the user with.
    """

    def _headers(headers):
        return confirmed(headers)

    return _headers


@pytest.fixture(scope="function")
def headers_for():
    """A token shaped the way login mints one, for any user."""

    def _headers(user):
        token = create_access_token(
            data={"sub": user.email, "id": user.id, "tenant_id": user.tenant_id},
            expires_delta=timedelta(minutes=30),
        )
        return {"Authorization": f"Bearer {token}"}

    return _headers


@pytest.fixture(scope="function")
def test_workspace(db_session):
    """
    The workspace the default test user belongs to, with its three roles.

    Registration seeds these roles for a real workspace, so a test user without
    one is a shape production never produces - and every route now declares a
    role, so a role-less user is refused everywhere.
    """
    from app.core.roles import seed_workspace_roles
    from app.models.tenant import Tenant

    tenant = Tenant(name=f"Test Workspace {uuid.uuid4().hex[:6]}")
    db_session.add(tenant)
    db_session.commit()
    db_session.refresh(tenant)
    return tenant, seed_workspace_roles(db_session, tenant.id)


@pytest.fixture(scope="function")
def test_user(db_session, test_workspace):
    """The workspace owner: an admin, the way registration creates one."""
    from app.core.roles import ROLE_ADMIN

    tenant, roles = test_workspace
    password = "SecurePass123!"
    hashed = hash_password(password)
    email = f"user_{uuid.uuid4().hex[:8]}@example.com"

    user = User(
        email=email,
        hashed_password=hashed,
        name="Test User",
        tenant_id=tenant.id,
        role_id=roles[ROLE_ADMIN].id,
    )
    db_session.add(user)
    db_session.commit()
    db_session.refresh(user)
    return user

@pytest.fixture(scope="function")
def auth_headers(test_user):
    """
    A token shaped exactly the way login mints one.

    login_for_access_token carries sub, id and tenant_id, and the request
    middleware reads the tenant from that claim to arm RLS before the handler
    runs. A sub-only token is a shape production never issues, and testing with
    one is how the suite ended up never exercising the tenant context at all.
    """
    access_token = create_access_token(
        data={
            "sub": test_user.email,
            "id": test_user.id,
            "tenant_id": test_user.tenant_id,
        },
        expires_delta=timedelta(minutes=30),
    )
    return {"Authorization": f"Bearer {access_token}"}


def pytest_collection_modifyitems(config, items):
    """
    An async test with no asyncio mark never runs, and pytest calls it a skip.

    asyncio_mode is strict here, so an `async def test_...` without
    @pytest.mark.asyncio (or a file-level pytestmark) is skipped with "async def
    function and no async plugin installed" - a line that reads like a plugin
    problem, in a run that otherwise says 553 passed. One such test sat in
    test_exports.py for a day: the CSV formula-injection guard it asserted had
    never executed.

    Collection fails here instead, naming the tests. Fix the mark; do not
    suppress this.
    """
    import inspect

    unmarked = [
        item
        for item in items
        if inspect.iscoroutinefunction(getattr(item, "function", None))
        and item.get_closest_marker("asyncio") is None
    ]
    if unmarked:
        names = "\n  ".join(item.nodeid for item in unmarked)
        raise pytest.UsageError(
            "These async tests have no asyncio mark, so pytest would skip them "
            "silently and the run would report success for assertions that never "
            "ran:\n  "
            + names
            + "\nAdd @pytest.mark.asyncio to each, or a module-level "
            "`pytestmark = pytest.mark.asyncio`."
        )


@pytest.fixture(autouse=True)
def handlers_write_in_the_test_transaction(request, monkeypatch):
    """
    An event handler that runs during a request must see the rows the test wrote.

    The handlers open their own worker session, which is right in production: a
    Celery task is handed an id and nothing else. In a test the whole test is one
    uncommitted transaction, so a second connection cannot see the workspace user
    the handler is being asked to write an audit row for, and the insert fails on
    a foreign key - a failure that only appears once the handlers actually run.

    This binds the handler's session to the test's own connection instead, in a
    savepoint, so a handler's commit is part of the test and rolls back with it.
    """
    if "db_session" not in request.fixturenames:
        return

    import app.database as database
    from sqlalchemy.orm import Session

    db_session = request.getfixturevalue("db_session")

    def session_on_the_test_connection():
        session = Session(
            bind=db_session.connection(), join_transaction_mode="create_savepoint"
        )
        session.info[database.CROSS_TENANT_SESSION] = True
        return session

    # Only the subscribers are redirected. app.database.worker_session stays as it
    # is, because other callers - the restore_admin script among them - use it to
    # open the real cross-tenant session and would be given the test's instead.
    for module in (
        "app.subscribers.crm_subscribers",
        "app.subscribers.inventory_subscribers",
    ):
        monkeypatch.setattr(f"{module}.worker_session", session_on_the_test_connection)


# ---------------------------------------------------------------------------
# The app served over the product's own role.
#
# Everything above runs the app on the owner connection, which is a superuser in
# CI, so row level security is bypassed for every request the suite makes. A
# route that returned another workspace's row would leave the suite green. This
# fixture is the shape that closes that: the app answers over crm_app, and the
# seeding happens on the owner connection, because creating a workspace and its
# first rows is cross-tenant work by nature and the policy rightly refuses it.
#
# The app-role engine is built here, once, with the same after_begin listener the
# app uses, so a file that converts to this fixture gets the policy for free and
# nobody has to remember the listener.
#
# Why the split and not "run everything as crm_app": pointed at crm_app alone the
# suite fails 504 and errors 544, and 302 of the 303 error lines in the first 35
# files are row-level security violations on tenants, because the fixtures create
# a workspace and its first rows directly. That is cross-tenant work the policy
# refuses from the app role, and it is the owner's job. Those numbers are a fact
# about the fixtures, not 504 broken features, and reverting this split to make
# them go away would put every request back on a superuser connection where the
# policies are bypassed and the suite cannot see a cross-workspace read at all.
# ---------------------------------------------------------------------------


def app_role_sessionmaker():
    """
    A sessionmaker for the product's role, with app.current_tenant wired up.

    A bare sessionmaker does not inherit the listener app.database registers on
    SessionLocal, so the tenant would never be set, every policy would match
    nothing, and a cross-tenant test would pass because the database looks
    empty. That failure is why this lives in one place.
    """
    from sqlalchemy import event

    from app.database import set_tenant_context

    url = os.environ.get("RLS_APP_DATABASE_URL")
    if not url:
        pytest.fail(
            "RLS_APP_DATABASE_URL is not set, so the app-role fixture cannot serve "
            "the API as the product's role. This fails rather than skips: a skip "
            "reports success for a check that never ran. tests/conftest.py sets it "
            "for the database the run owns."
        )
    engine = create_engine(url, pool_size=5, max_overflow=0)
    Session = sessionmaker(bind=engine, autoflush=False, autocommit=False)
    event.listen(Session, "after_begin", set_tenant_context)
    return engine, Session


@pytest_asyncio.fixture(scope="function")
async def app_role_client():
    """
    (client, owner_session): the API as crm_app, and a connection that seeds.

    One session per request, the way the product works. A single shared session
    keeps its first transaction open, so after_begin fires once and every later
    request inherits the first caller's tenant - which is not the app under test.
    The owner session commits, because the app-role connection is a different
    connection and can only see committed rows.
    """
    engine, Session = app_role_sessionmaker()
    owner_engine = create_engine(settings.DATABASE_URL, pool_size=2, max_overflow=0)
    owner_session = sessionmaker(bind=owner_engine, autoflush=False, autocommit=False)()

    # This session commits for real, so what the test writes through it stays in
    # the database after the rollback that covers everything else. See
    # _remove_what_this_test_committed.
    high_water = _highest_workspace_id(owner_session)

    def override_get_db():
        session = Session()
        try:
            yield session
        finally:
            session.close()

    def override_get_identity_db():
        # Production's get_identity_db hands out worker_session(), which declares
        # the cross-tenant bypass: login has to find a user before any tenant is
        # known, and a public pay link has to read an invoice from a token alone.
        # Overriding it with the tenant-scoped session made every public route
        # answer "this payment link is not valid", because the policy hid the row
        # from a session that had no tenant and no bypass - a fixture that did not
        # match the code it was standing in for.
        session = Session()
        session.info[CROSS_TENANT_SESSION] = True
        try:
            yield session
        finally:
            session.close()

    fastapi_app.dependency_overrides[get_db] = override_get_db
    fastapi_app.dependency_overrides[get_identity_db] = override_get_identity_db
    try:
        async with AsyncClient(
            transport=ASGITransport(app=fastapi_app), base_url="http://test", timeout=10.0
        ) as client:
            yield client, owner_session
    finally:
        fastapi_app.dependency_overrides.clear()
        _remove_what_this_test_committed(owner_session, high_water)
        owner_session.close()
        owner_engine.dispose()
        engine.dispose()
