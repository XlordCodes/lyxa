# tests/integration/test_migration_downgrades.py
"""
Every migration rolls back, one step at a time, and the schema comes back.

`alembic upgrade head` is the only migration check the build had, and it says
nothing about the way back. A migration that cannot be rolled back turns a bad
deploy into a long night: the code can go back, the database cannot.

This walks the whole chain down one revision at a time on a scratch database,
then up again, and compares the result to alembic/expected_schema.sql. Each step
is one migration's own downgrade, so a stub or a broken one names itself in the
failure.

A scratch database needs CREATEDB. When that is not available the test fails
rather than skips, for the same reason the schema comparison does: a skip
reports success for a check that never ran.
"""
import os
import shutil
import subprocess
import sys
import uuid
from pathlib import Path

import pytest
from alembic.script import ScriptDirectory
from alembic.config import Config
from sqlalchemy import create_engine, text
from sqlalchemy.engine import make_url

BACKEND = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(BACKEND / "scripts"))

from schema_normalise import normalise_dump  # noqa: E402

EXPECTED = BACKEND / "alembic" / "expected_schema.sql"


def _with_database(dsn: str, database: str) -> str:
    """
    The same connection string pointed at another database.

    Built by editing the string rather than re-rendering a URL, because a Unix
    socket host renders as %2Ftmp%2Fpgdata and alembic's config reader treats a
    bare % as an interpolation. Keeping whatever escaping the caller used is
    what makes this work locally and over TCP in CI.
    """
    if "?" in dsn:
        head, query = dsn.split("?", 1)
        return head.rsplit("/", 1)[0] + "/" + database + "?" + query
    return dsn.rsplit("/", 1)[0] + "/" + database


def _urls():
    base_dsn = os.environ["DATABASE_URL"]
    scratch_name = f"crm_downgrade_{uuid.uuid4().hex[:8]}"
    return (
        make_url(base_dsn),
        _with_database(base_dsn, "postgres"),
        _with_database(base_dsn, scratch_name),
        scratch_name,
    )


def _run(args, database_url):
    env = dict(os.environ)
    env["DATABASE_URL"] = database_url
    result = subprocess.run(
        args, cwd=str(BACKEND), env=env, capture_output=True, text=True
    )
    return result


def test_every_migration_rolls_back_and_the_schema_comes_back():
    if shutil.which("pg_dump") is None:
        pytest.fail(
            "pg_dump is not installed, so the schema could not be compared after the "
            "rollback. Install the PostgreSQL client tools and run the suite again."
        )

    parsed, admin_dsn, scratch_dsn, scratch_name = _urls()
    admin_engine = create_engine(admin_dsn, isolation_level="AUTOCOMMIT")
    try:
        with admin_engine.connect() as conn:
            conn.execute(text(f'CREATE DATABASE "{scratch_name}"'))
    except Exception as exc:  # noqa: BLE001 - the message is the point
        pytest.fail(
            "Could not create a scratch database, so the rollback chain was not tested. "
            "This fails rather than skips because a skip reports success for a check that "
            f"never ran. The database role needs CREATEDB. Error: {exc}"
        )
    finally:
        admin_engine.dispose()

    try:
        up = _run([sys.executable, "-m", "alembic", "upgrade", "head"], scratch_dsn)
        assert up.returncode == 0, f"alembic upgrade head failed:\n{up.stderr[-2000:]}"

        cfg = Config(str(BACKEND / "alembic.ini"))
        cfg.set_main_option("script_location", str(BACKEND / "alembic"))
        chain = list(ScriptDirectory.from_config(cfg).walk_revisions())

        for rev in chain:
            step = _run([sys.executable, "-m", "alembic", "downgrade", "-1"], scratch_dsn)
            assert step.returncode == 0, (
                f"downgrading past {rev.revision} failed, so that migration cannot be "
                "rolled back. A downgrade that runs but does nothing exits 0 and shows up "
                "here as a later step tripping over the object it left behind, so read the "
                f"error below for the object that was never dropped:\n{step.stderr[-2000:]}"
            )
            # A downgrade that runs but changes nothing exits 0 and leaves the
            # damage for a later step to trip over, so the version table is
            # checked after every step: this names the migration that lied.
            current = _run([sys.executable, "-m", "alembic", "current"], scratch_dsn)
            assert current.returncode == 0, current.stderr[-2000:]
            expected = rev.down_revision or ""
            if isinstance(expected, (tuple, list)):
                expected = expected[0]
            seen = current.stdout.strip().split()[0] if current.stdout.strip() else ""
            assert seen == expected, (
                f"after downgrading {rev.revision} the database reports {seen or 'base'} "
                f"instead of {expected or 'base'}: that migration's downgrade did not undo it"
            )

        down = _run([sys.executable, "-m", "alembic", "current"], scratch_dsn)
        assert down.returncode == 0, down.stderr[-2000:]
        assert "head" not in down.stdout and not down.stdout.strip(), (
            "the chain still reports a revision after downgrading every one of them: "
            f"{down.stdout.strip()}"
        )

        # Base means nothing left: a table or a column still standing is a
        # downgrade that did not undo its migration.
        scratch_engine = create_engine(scratch_dsn)
        try:
            with scratch_engine.connect() as conn:
                left = conn.execute(
                    text(
                        "select table_name from information_schema.tables "
                        "where table_schema = 'public' and table_name <> 'alembic_version'"
                    )
                ).scalars().all()
        finally:
            scratch_engine.dispose()
        assert left == [], (
            "downgrading every migration left these tables behind, so their downgrades do "
            f"not undo them: {sorted(left)}"
        )

        again = _run([sys.executable, "-m", "alembic", "upgrade", "head"], scratch_dsn)
        assert again.returncode == 0, f"upgrading again failed:\n{again.stderr[-2000:]}"

        args = ["pg_dump", "--schema-only", "--no-owner", "--no-privileges"]
        host = parsed.query.get("host") or parsed.host
        if host:
            args += ["-h", str(host)]
        if parsed.username:
            args += ["-U", str(parsed.username)]
        env = dict(os.environ)
        if parsed.password:
            env["PGPASSWORD"] = parsed.password
        dump = subprocess.run(
            args + ["-d", scratch_name], capture_output=True, text=True, env=env
        )
        assert dump.returncode == 0, f"pg_dump failed:\n{dump.stderr[-2000:]}"
        assert normalise_dump(dump.stdout) == normalise_dump(EXPECTED.read_text()), (
            "the schema after down and up again does not match alembic/expected_schema.sql"
        )
    finally:
        admin_engine = create_engine(admin_dsn, isolation_level="AUTOCOMMIT")
        try:
            with admin_engine.connect() as conn:
                conn.execute(text(f'DROP DATABASE IF EXISTS "{scratch_name}" WITH (FORCE)'))
        finally:
            admin_engine.dispose()
