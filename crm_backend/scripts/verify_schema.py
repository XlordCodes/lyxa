#!/usr/bin/env python3
"""
Prove that the migrations build the schema in alembic/expected_schema.sql.

A squashed migration is a claim about a schema. This checks the claim instead of
trusting it: it builds a throwaway database with `alembic upgrade head`, dumps it
with `pg_dump --schema-only`, and diffs the dump against the checked-in file. Any
difference - a table, a column, a type, a default, a nullability, an index, a
constraint, a policy - fails.

    DATABASE_URL=postgresql://user@host/db python scripts/verify_schema.py

    # keep the scratch database to look at it
    python scripts/verify_schema.py --keep

Needs pg_dump on PATH and permission to create a database on the same server.
"""

import argparse
import difflib
import os
import subprocess
import sys
import uuid
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from sqlalchemy import create_engine
from sqlalchemy.engine import make_url

from schema_normalise import normalise_dump

EXPECTED = Path(__file__).resolve().parents[1] / "alembic" / "expected_schema.sql"


def _pg_args(url):
    """pg_dump connection arguments for a SQLAlchemy URL."""
    args = []
    host = url.query.get("host") or url.host
    if host:
        args += ["-h", str(host)]
    if url.port:
        args += ["-p", str(url.port)]
    if url.username:
        args += ["-U", url.username]
    return args


def _render(url):
    """
    A URL string for a subprocess.

    render_as_string percent-encodes the query string, and alembic's ini parsing
    then reads "%2F" as a config interpolation and refuses the URL.
    """
    auth = ""
    if url.username:
        auth = url.username + (f":{url.password}" if url.password else "") + "@"
    host = url.host or ""
    port = f":{url.port}" if url.port else ""
    query = "?" + "&".join(f"{key}={value}" for key, value in url.query.items()) if url.query else ""
    return f"{url.drivername}://{auth}{host}{port}/{url.database}{query}"


def dump_schema(url, database):
    env = dict(os.environ)
    if url.password:
        env["PGPASSWORD"] = url.password
    result = subprocess.run(
        ["pg_dump", "--schema-only", "--no-owner", "--no-privileges",
         *_pg_args(url), "-d", database],
        capture_output=True, text=True, env=env,
    )
    if result.returncode != 0:
        raise SystemExit(f"pg_dump failed: {result.stderr.strip()}")
    return result.stdout


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--keep", action="store_true", help="leave the scratch database behind")
    args = parser.parse_args()

    database_url = os.environ.get("DATABASE_URL")
    if not database_url:
        raise SystemExit("DATABASE_URL is not set")

    url = make_url(database_url)
    scratch = f"schema_check_{uuid.uuid4().hex[:8]}"

    admin = create_engine(
        url.set(database="postgres"), isolation_level="AUTOCOMMIT"
    )
    with admin.connect() as connection:
        connection.exec_driver_sql(f'CREATE DATABASE "{scratch}"')

    scratch_url = url.set(database=scratch)
    try:
        upgrade = subprocess.run(
            [sys.executable, "-m", "alembic", "upgrade", "head"],
            cwd=str(Path(__file__).resolve().parents[1]),
            env={**os.environ, "DATABASE_URL": _render(scratch_url)},
            capture_output=True, text=True,
        )
        if upgrade.returncode != 0:
            print(upgrade.stdout[-3000:])
            print(upgrade.stderr[-3000:])
            raise SystemExit("alembic upgrade head failed on a fresh database")

        actual = dump_schema(url, scratch)
    finally:
        if not args.keep:
            with admin.connect() as connection:
                connection.exec_driver_sql(f'DROP DATABASE IF EXISTS "{scratch}"')
        else:
            print(f"Kept scratch database {scratch}")

    expected = normalise_dump(EXPECTED.read_text())
    actual = normalise_dump(actual)
    if actual == expected:
        print(f"Schema matches {EXPECTED.relative_to(Path.cwd()) if EXPECTED.is_relative_to(Path.cwd()) else EXPECTED}")
        return 0

    diff = list(difflib.unified_diff(
        expected.splitlines(keepends=True),
        actual.splitlines(keepends=True),
        fromfile=str(EXPECTED),
        tofile=f"{scratch} (alembic upgrade head)",
    ))
    print("".join(diff[:400]))
    print(f"\nSchema differs from {EXPECTED}: {len(diff)} diff lines.")
    print("Either the migration changed and the artifact was not refreshed, or the "
          "migration no longer builds the schema it claims to.")
    return 1


if __name__ == "__main__":
    raise SystemExit(main())
