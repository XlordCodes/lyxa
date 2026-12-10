"""
Normalise a `pg_dump --schema-only` dump so two dumps of the same schema compare
equal even when they were taken by different PostgreSQL client versions.

Three things in a dump say nothing about the schema and change between client
versions or between runs:

  * pg_dump 17.6+ wraps the dump in `\\restrict <token>` / `\\unrestrict <token>`
    psql meta-commands. The token is random per run.
  * the header records the server and client versions it was taken with.
  * the session prologue (`SET statement_timeout = 0;` and friends, and
    `SELECT pg_catalog.set_config(...)`) gains and loses entries between client
    versions - pg_dump 17 adds `SET transaction_timeout = 0;`, for example.

Dropping them keeps the check honest - every statement that creates or alters an
object is still compared byte for byte, in order - while making the artifact
portable across the pg_dump on a developer's machine and the one in CI.

CI pins the Postgres service to the major the artifact was dumped from
(pgvector/pgvector:pg16 in .github/workflows/ci.yml), so the comparison runs
there instead of skipping. Moving that image to another major means
regenerating alembic/expected_schema.sql in the same commit.

What this cannot fix is the server's own deparser. `pg_get_viewdef` renders the
same view with different (redundant) table qualification on different server
majors, so two dumps of the same schema taken from different server versions can
still differ inside a view body. Callers compare `server_major()` and decide
what to do about that; scripts/verify_schema.py and
tests/integration/test_schema_matches_models.py are the version-proof guards.
"""

import re

_RESTRICT_LINE = re.compile(r"^\\(?:un)?restrict[^\n]*\n", re.MULTILINE)
_VERSION_HEADER = re.compile(r"^-- Dumped (?:from database|by pg_dump) version [^\n]*\n", re.MULTILINE)
_DB_VERSION = re.compile(r"^-- Dumped from database version (\S+)", re.MULTILINE)
_FIRST_STATEMENT = re.compile(r"^(?:CREATE|ALTER|COMMENT|DO)\s", re.MULTILINE)
_PROLOGUE_SETTING = re.compile(
    r"^(?:SET [^\n]*|SELECT pg_catalog\.set_config\([^\n]*)\n", re.MULTILINE
)
_BLANK_RUN = re.compile(r"\n{3,}")


def normalise_dump(sql: str) -> str:
    """The schema-bearing body of a dump, without client-version noise."""
    sql = _RESTRICT_LINE.sub("", sql)

    match = _FIRST_STATEMENT.search(sql)
    cut = match.start() if match else 0
    prologue, body = sql[:cut], sql[cut:]

    prologue = _VERSION_HEADER.sub("", prologue)
    prologue = _PROLOGUE_SETTING.sub("", prologue)
    prologue = _BLANK_RUN.sub("\n\n", prologue).strip("\n")
    body = _BLANK_RUN.sub("\n\n", body).strip("\n")

    return (prologue + "\n\n" + body).strip("\n") + "\n"


def server_version(dump: str) -> str | None:
    """The PostgreSQL server version a dump was taken from, as pg_dump wrote it."""
    match = _DB_VERSION.search(dump)
    return match.group(1) if match else None


def server_major(dump: str) -> str | None:
    """The server major version ("16" from "16.4"), which decides how it deparses."""
    version = server_version(dump)
    return version.split(".")[0] if version else None
