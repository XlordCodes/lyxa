# tests/integration/test_schema_matches_expected.py
"""
The migrations have to build exactly the schema in alembic/expected_schema.sql.

The alembic chain is one squashed revision now. A squashed migration is a claim
about a schema, and the way it goes wrong is quietly: someone edits it, the tests
still pass because they only exercise the tables they use, and the missing index
or constraint is found in production. The checked-in dump is the schema as it was
proven identical to the chain it replaced, and this test re-proves it against the
database the suite is running on - which CI builds with `alembic upgrade head`.

A missing pg_dump is a failure, not a skip. It used to skip, and a skip reports
green for a comparison that never happened: this test passed locally for a day
while the migration it was meant to guard had added a table no model described.
Install the client tools (`apt-get install -y postgresql-client`, or
`brew install libpq` and put its bin on PATH) or run
scripts/verify_schema.py, which builds a throwaway database instead of dumping
the one the suite uses.

The one remaining skip is a server-major mismatch, which is not a missing
prerequisite: a text comparison across majors says nothing either way, and the
reason it says nothing is printed with the skip.
"""

import os
import shutil
import subprocess
import sys
from pathlib import Path

import pytest
from sqlalchemy.engine import make_url

from app.core.config import settings

BACKEND = Path(__file__).resolve().parents[2]
EXPECTED = BACKEND / "alembic" / "expected_schema.sql"

sys.path.insert(0, str(BACKEND / "scripts"))
from schema_normalise import normalise_dump, server_major  # noqa: E402


def test_the_migrations_build_the_expected_schema():
    if shutil.which("pg_dump") is None:
        pytest.fail(
            "pg_dump is not installed, so the schema was not compared against "
            "alembic/expected_schema.sql. Install the PostgreSQL client tools "
            "(`apt-get install -y postgresql-client`, or `brew install libpq` and add "
            "its bin to PATH) and run the suite again. This fails rather than skips "
            "because a skip here reports success for a check that never ran."
        )

    url = make_url(settings.DATABASE_URL)
    args = ["pg_dump", "--schema-only", "--no-owner", "--no-privileges"]
    host = url.query.get("host") or url.host
    if host:
        args += ["-h", str(host)]
    if url.port:
        args += ["-p", str(url.port)]
    if url.username:
        args += ["-U", url.username]

    env = dict(os.environ)
    if url.password:
        env["PGPASSWORD"] = url.password

    result = subprocess.run(args + ["-d", url.database], capture_output=True, text=True, env=env)
    if result.returncode != 0:
        pytest.fail(
            "pg_dump is installed but could not read this database, so the schema was "
            f"not compared: {result.stderr.strip()}"
        )

    expected_raw = EXPECTED.read_text()
    expected_major = server_major(expected_raw)
    actual_major = server_major(result.stdout)
    if expected_major and actual_major and expected_major != actual_major:
        pytest.skip(
            f"the artifact was dumped from PostgreSQL {expected_major} and this database is "
            f"{actual_major}; the deparser renders identical views differently across majors "
            "(redundant table qualification), so a text comparison across majors says nothing "
            "about the schema. test_schema_matches_models.py is the version-proof guard, and "
            "scripts/verify_schema.py re-proves the artifact on a matching server. "
            "CI pins the service to the artifact's major so this does not skip there; "
            "if you are seeing this in CI, the pin and the artifact have drifted apart."
        )

    expected = normalise_dump(expected_raw)
    actual = normalise_dump(result.stdout)
    assert actual == expected, (
        "The database does not match alembic/expected_schema.sql. Either the "
        "squashed migration changed without the artifact being refreshed, or the "
        "database was built by something else. Run scripts/verify_schema.py to "
        "see the diff."
    )
