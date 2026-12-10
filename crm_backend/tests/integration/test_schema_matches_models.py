# tests/integration/test_schema_matches_models.py
"""
The database the migrations build has to match the models.

This is the guard that works everywhere. Alembic compares the models' metadata
against the live database and reports any table, column, type, nullability,
index, foreign key, unique constraint or server default that differs. It does
not care which PostgreSQL version answers, which is why it runs in CI: the
checked-in dump (test_schema_matches_expected.py) can only be compared against a
server of the same major version, because the server's deparser renders the same
view differently across majors.

The failure it catches is the quiet one: someone edits the squashed migration,
the app still starts, the suite still passes because the tests only touch the
columns they use, and the missing index or the wrong nullability ships.

Not covered: anything the models do not describe - row-level security policies,
views, triggers, functions. Those live only in the migrations.
"""

from alembic.autogenerate import compare_metadata
from alembic.migration import MigrationContext

from app.database import Base
from app.models import *  # noqa: F401,F403 - importing the package registers every model
from tests.conftest import engine


def test_the_database_matches_the_models():
    with engine.connect() as connection:
        context = MigrationContext.configure(
            connection,
            opts={"compare_type": True, "compare_server_default": True},
        )
        diff = compare_metadata(context, Base.metadata)

    assert diff == [], (
        "The migrated database and the models disagree. Either a migration is "
        "missing or the models were changed without one:\n"
        + "\n".join(str(item) for item in diff)
    )
