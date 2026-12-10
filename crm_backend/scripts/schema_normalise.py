"""
Normalise a `pg_dump --schema-only` dump so two dumps of the same schema compare
equal even when they were taken by different pg_dump versions.

Three things in a dump say nothing about the schema and change between client
versions or between runs:

  * pg_dump 17.6+ wraps the dump in `\\restrict <token>` / `\\unrestrict <token>`
    psql meta-commands. The token is random per run.
  * the header records the server and client versions it was taken with.
  * the amount of blank padding at the end of the file has changed between
    releases.

Dropping them keeps the check honest - tables, columns, types, defaults,
nullability, indexes, constraints and policies are all still compared byte for
byte - while making the artifact portable across the pg_dump on a developer's
machine and the one in CI.
"""

import re

_RESTRICT_LINE = re.compile(r"^\\(?:un)?restrict[ \t]+\S+[ \t]*\n", re.MULTILINE)
_VERSION_LINE = re.compile(r"^-- Dumped (?:from database|by pg_dump) version .*\n", re.MULTILINE)


def normalise_dump(sql: str) -> str:
    """The schema-bearing body of a dump, without client-version noise."""
    sql = _RESTRICT_LINE.sub("", sql)
    sql = _VERSION_LINE.sub("", sql)
    return sql.rstrip("\n") + "\n"
