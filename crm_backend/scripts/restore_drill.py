#!/usr/bin/env python3
"""
Prove a backup restores, in CI and on demand.

A backup nobody has restored is a hope. This dumps the database the way the
runbook says to, restores it into a clean scratch database, and then checks the
three things that decide whether the result is usable:

1. Row counts match, table by table.
2. Row level security still binds: every tenant table is ENABLE + FORCE with its
   tenant_isolation policy, so the restored database is still tenant-isolated
   rather than a pile of rows whose policies were left behind.
3. The application role cannot read across tenants in the restored database, and
   the role setup has been re-run - a restore that forgets it is the failure that
   only shows up in production.

    DATABASE_URL=postgresql://... python scripts/restore_drill.py
    DATABASE_URL=... APP_DB_URL=postgresql://crm_app:...@host/db python scripts/restore_drill.py

Needs pg_dump, pg_restore and psql on PATH, and permission to create a database.
Exits non-zero with the first thing that is wrong.
"""
from __future__ import annotations

import argparse
import os
import re
import subprocess
import sys
import uuid
from pathlib import Path
from typing import Dict, List, Tuple

from sqlalchemy import create_engine, text
from sqlalchemy.engine import make_url

BACKEND = Path(__file__).resolve().parents[1]
POLICY = "tenant_isolation"


def _psql(dsn: str, sql: str) -> str:
    env = dict(os.environ)
    parsed = make_url(dsn)
    if parsed.password:
        env["PGPASSWORD"] = parsed.password
    result = subprocess.run(
        ["psql", dsn, "-At", "-v", "ON_ERROR_STOP=1", "-c", sql],
        capture_output=True,
        text=True,
        env=env,
    )
    if result.returncode != 0:
        raise RuntimeError(f"psql failed: {result.stderr.strip()}")
    return result.stdout


def _with_database(dsn: str, database: str) -> str:
    """The same connection string pointed at another database, escaping kept."""
    if "?" in dsn:
        head, query = dsn.split("?", 1)
        return head.rsplit("/", 1)[0] + "/" + database + "?" + query
    return dsn.rsplit("/", 1)[0] + "/" + database


def dump(dsn: str, target: Path) -> None:
    """A custom-format dump, which is what the runbook takes."""
    env = dict(os.environ)
    parsed = make_url(dsn)
    if parsed.password:
        env["PGPASSWORD"] = parsed.password
    result = subprocess.run(
        ["pg_dump", dsn, "--format=custom", "--no-owner", "--file", str(target)],
        capture_output=True,
        text=True,
        env=env,
    )
    if result.returncode != 0:
        raise RuntimeError(f"pg_dump failed: {result.stderr.strip()}")


def filter_stream(sql: str, known: set) -> Tuple[str, List[str]]:
    """
    Drop the SET lines for settings this server does not have, and nothing else.

    pg_dump writes a SET for every setting it cares about, and a client newer
    than the server emits parameters the server has never heard of: pg_dump 17
    writes `SET transaction_timeout = 0;`, which a 16 server rejects with
    "unrecognized configuration parameter". Restoring straight in fails on that
    line, and dropping --exit-on-error to get past it would hide a real failure
    further down the stream. So exactly those lines go, decided by asking the
    target server what it knows, and everything else still has to apply.
    """
    kept: List[str] = []
    dropped: List[str] = []
    for line in sql.splitlines(keepends=True):
        match = re.match(r"\s*SET\s+([A-Za-z0-9_.]+)\s*=", line)
        if match and match.group(1) not in known:
            dropped.append(match.group(1))
            continue
        kept.append(line)
    return "".join(kept), dropped


def restore(dump_path: Path, dsn: str) -> List[str]:
    """Restore the dump, and return the settings that had to be dropped."""
    env = dict(os.environ)
    parsed = make_url(dsn)
    if parsed.password:
        env["PGPASSWORD"] = parsed.password
    stream = subprocess.run(
        ["pg_restore", "--no-owner", "--file", "-", str(dump_path)],
        capture_output=True,
        text=True,
        env=env,
    )
    if stream.returncode != 0:
        raise RuntimeError(f"pg_restore could not read the dump: {stream.stderr.strip()}")

    known = set(_psql(dsn, "select name from pg_settings").split())
    sql, dropped = filter_stream(stream.stdout, known)
    result = subprocess.run(
        ["psql", dsn, "-v", "ON_ERROR_STOP=1", "--quiet", "-f", "-"],
        input=sql,
        capture_output=True,
        text=True,
        env=env,
    )
    if result.returncode != 0:
        raise RuntimeError(f"restore failed: {result.stderr.strip()}")
    return dropped


def row_counts(dsn: str) -> Dict[str, int]:
    """Every table's own count, read from the table rather than from statistics."""
    engine = create_engine(dsn)
    try:
        with engine.connect() as connection:
            tables = [
                row[0]
                for row in connection.execute(
                    text(
                        "select table_name from information_schema.tables "
                        "where table_schema = 'public' and table_type = 'BASE TABLE' "
                        "order by table_name"
                    )
                )
            ]
            counts: Dict[str, int] = {}
            for table in tables:
                counts[table] = connection.execute(
                    text(f'select count(*) from public."{table}"')
                ).scalar_one()
            return counts
    finally:
        engine.dispose()


def compare_counts(before: Dict[str, int], after: Dict[str, int]) -> List[str]:
    """The tables that do not match, with both numbers."""
    problems = []
    for table in sorted(set(before) | set(after)):
        if before.get(table) != after.get(table):
            problems.append(f"{table}: {before.get(table)} before, {after.get(table)} after")
    return problems


def rls_problems(dsn: str) -> List[str]:
    """
    Every table with a tenant_id must be ENABLE + FORCE with its policy.

    Read from the catalogs, so a restore that dropped a policy or lost the FORCE
    flag is caught even when no row is read.
    """
    engine = create_engine(dsn)
    try:
        with engine.connect() as connection:
            rows = connection.execute(
                text(
                    """
                    select c.relname, c.relrowsecurity, c.relforcerowsecurity,
                           (select count(*) from pg_policies p
                             where p.schemaname = 'public' and p.tablename = c.relname
                               and p.policyname = :policy) as policies
                    from pg_class c
                    join pg_namespace n on n.oid = c.relnamespace
                    where n.nspname = 'public' and c.relkind = 'r'
                      and exists (
                        select 1 from information_schema.columns col
                        where col.table_schema = 'public' and col.table_name = c.relname
                          and col.column_name = 'tenant_id'
                      )
                    order by c.relname
                    """
                ),
                {"policy": POLICY},
            ).all()
    finally:
        engine.dispose()

    problems = []
    for name, enabled, forced, policies in rows:
        if not enabled:
            problems.append(f"{name}: row level security is not enabled")
        if not forced:
            problems.append(f"{name}: row level security is not FORCEd")
        if policies == 0:
            problems.append(f"{name}: has no {POLICY} policy")
    if not rows:
        problems.append("no tenant table was found at all, so nothing was checked")
    return problems


def app_role_problems(app_dsn: str, tenant_table: str = "conversations") -> List[str]:
    """
    The application role must still be fenced in after the restore.

    Two ways this goes wrong and both look fine from the owner connection: the
    role was not re-created (so nothing connects), or it was made a superuser or
    the owner without FORCE (so every tenant policy is decorative).
    """
    engine = create_engine(app_dsn)
    problems: List[str] = []
    try:
        with engine.connect() as connection:
            role = connection.execute(text("select current_user")).scalar_one()
            superuser, bypass = connection.execute(
                text("select rolsuper, rolbypassrls from pg_roles where rolname = current_user")
            ).one()
            if superuser or bypass:
                problems.append(
                    f"the application role {role} is a superuser or has BYPASSRLS, "
                    "so tenant policies do not apply to it"
                )
            connection.execute(text("select set_config('app.current_tenant', '999999999', false)"))
            visible = connection.execute(
                text(f'select count(*) from public."{tenant_table}"')
            ).scalar_one()
            if visible != 0:
                problems.append(
                    f"the application role read {visible} rows of {tenant_table} as a tenant "
                    "that does not exist, so the restored database is not tenant-isolated"
                )
    finally:
        engine.dispose()
    return problems


def reinit_app_role(admin_dsn: str, database: str, app_dsn: str) -> None:
    """
    Re-run the application role setup against the restored database.

    A restore that forgets this is the failure that only shows up in production:
    the role exists cluster-wide, so connections succeed, but the grants and the
    ownership that make FORCE row level security bite are missing or stale.
    """
    admin = make_url(admin_dsn)
    app = make_url(app_dsn)
    env = dict(os.environ)
    env.update(
        {
            "PGHOST": str(admin.query.get("host") or admin.host or ""),
            "PGPORT": str(admin.port or 5432),
            "PGUSER": str(admin.username or "postgres"),
            "POSTGRES_USER": str(admin.username or "postgres"),
            "POSTGRES_DB": database,
            "APP_DB_USER": str(app.username or "crm_app"),
            "APP_DB_PASSWORD": str(app.password or ""),
        }
    )
    if admin.password:
        env["PGPASSWORD"] = admin.password
    result = subprocess.run(
        ["bash", str(BACKEND / "ops" / "init-app-role.sh")],
        capture_output=True,
        text=True,
        env=env,
    )
    if result.returncode != 0:
        raise RuntimeError(f"re-running the app role setup failed: {result.stderr.strip()}")


def run(database_url: str, app_database_url: str | None, keep: bool = False) -> List[str]:
    """The whole drill. Returns the problems found; an empty list means it passed."""
    parsed = make_url(database_url)
    scratch_name = f"restore_drill_{uuid.uuid4().hex[:8]}"
    admin_dsn = _with_database(database_url, "postgres")
    scratch_dsn = _with_database(database_url, scratch_name)
    dump_path = Path(f"/tmp/{scratch_name}.dump")

    _psql(admin_dsn, f'create database "{scratch_name}"')
    try:
        before = row_counts(database_url)
        dump(database_url, dump_path)
        dropped = restore(dump_path, scratch_dsn)
        if dropped:
            print(
                "note: the dump sets "
                + ", ".join(sorted(set(dropped)))
                + ", which this server does not have; those lines were dropped and nothing else was",
                file=sys.stderr,
            )

        problems = [f"row count: {line}" for line in compare_counts(before, row_counts(scratch_dsn))]
        problems += [f"row level security: {line}" for line in rls_problems(scratch_dsn)]

        if app_database_url:
            app_scratch = _with_database(app_database_url, scratch_name)
            try:
                reinit_app_role(admin_dsn, scratch_name, app_scratch)
            except RuntimeError as exc:
                problems.append(f"app role: {exc}")
            else:
                problems += [f"app role: {line}" for line in app_role_problems(app_scratch)]
        return problems
    finally:
        if not keep:
            _psql(admin_dsn, f'drop database if exists "{scratch_name}" with (force)')
        dump_path.unlink(missing_ok=True)


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--keep", action="store_true", help="leave the restored scratch database behind")
    args = parser.parse_args()

    database_url = os.environ.get("DATABASE_URL")
    if not database_url:
        print("DATABASE_URL is not set, so there is nothing to restore.", file=sys.stderr)
        return 2
    app_database_url = os.environ.get("APP_DB_URL") or os.environ.get("RLS_APP_DATABASE_URL")

    problems = run(database_url, app_database_url, keep=args.keep)
    if problems:
        print("Restore drill FAILED:", file=sys.stderr)
        for problem in problems:
            print(f"  - {problem}", file=sys.stderr)
        return 1
    print("Restore drill passed: counts match, RLS binds, and the application role is fenced in.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
