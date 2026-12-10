# alembic/env.py
import sys
import os
from logging.config import fileConfig
from sqlalchemy import engine_from_config
from sqlalchemy import pool
from alembic import context

# --- Project-specific setup ---
# Add the project root to the system path to allow imports from 'app'
# This assumes this file is located in /alembic/env.py
sys.path.insert(0, os.path.realpath(os.path.join(os.path.dirname(__file__), '..')))

# Import the Base model so Alembic can detect table changes
from app.models import Base
# Import the centralized settings to get the DB URL
from app.core.config import settings

# Access the Alembic configuration object
config = context.config

# Configure logging using the config file if present
if config.config_file_name is not None:
    fileConfig(config.config_file_name)

# Set target metadata for autogenerate support
target_metadata = Base.metadata

# --- Database URL Configuration ---
# Overwrite alembic.ini database URL with the application setting
# This ensures we always migrate the correct database.
config.set_main_option("sqlalchemy.url", settings.DATABASE_URL)


def refuse_unknown_stamp(connection) -> None:
    """
    Stop with instructions when this database is stamped with a revision this
    codebase does not contain.

    The migration history was squashed into a single baseline
    (0001_baseline). A database created before that squash still carries the
    old revision id in alembic_version, and alembic's own reaction is
    "Can't locate revision identified by '0003_roles_backfill'", which tells an
    operator nothing about what to do and reads like a bug in the code.

    It is not a bug in the code: it is a database that predates the squash. So
    say that, name the fix, and change nothing. Stamping is the operator's
    decision because it tells alembic to trust the database instead of
    migrating it, and that is only safe after someone has looked at the schema.
    """
    from alembic.script import ScriptDirectory

    has_table = connection.exec_driver_sql(
        "SELECT to_regclass('public.alembic_version')"
    ).scalar()
    if not has_table:
        return

    script = ScriptDirectory.from_config(config)
    rows = connection.exec_driver_sql("SELECT version_num FROM alembic_version").fetchall()
    for (revision,) in rows:
        try:
            script.get_revision(revision)
        except Exception:
            baseline = script.get_revision("0001_baseline").revision
            sys.stderr.write(
                "\n"
                "This database is stamped with revision "
                f"'{revision}', which this codebase does not contain.\n"
                "\n"
                "That is what a database created before the migration history was\n"
                "squashed into one baseline looks like: alembic_version still names a\n"
                "revision that no longer exists, so no migration can run. Nothing has\n"
                "been changed.\n"
                "\n"
                "The fix is to record what this database already contains, then let the\n"
                "revisions after the baseline apply on top of it:\n"
                "\n"
                f"    alembic stamp {baseline}\n"
                "    alembic upgrade head\n"
                "\n"
                "Stamp only after comparing the live schema with the baseline\n"
                f"(crm_backend/alembic/versions/0001_baseline_baseline.py, or the dump in\n"
                "crm_backend/alembic/expected_schema.sql). Stamping tells alembic to trust\n"
                "the database instead of building it, so stamping a schema that does not\n"
                "match skips the statements that would have fixed it.\n"
                "\n"
            )
            raise SystemExit(1)


def run_migrations_offline() -> None:
    """
    Run migrations in 'offline' mode.
    Configures the context with the URL directly, bypassing engine creation.
    """
    url = config.get_main_option("sqlalchemy.url")
    context.configure(
        url=url,
        target_metadata=target_metadata,
        literal_binds=True,
        dialect_opts={"paramstyle": "named"},
    )

    with context.begin_transaction():
        context.run_migrations()


def run_migrations_online() -> None:
    """
    Run migrations in 'online' mode.
    Creates an Engine and associates a connection with the context.
    """
    connectable = engine_from_config(
        config.get_section(config.config_ini_section, {}),
        prefix="sqlalchemy.",
        poolclass=pool.NullPool,
    )

    with connectable.connect() as connection:
        # Migrations cross tenants by nature: a data migration reads and rewrites
        # every row. Declare it, or the tenant policies hide the rows it is
        # supposed to migrate. Session-level, so it survives the transactions
        # Alembic opens and closes on this connection.
        connection.exec_driver_sql(
            "SELECT set_config('app.current_tenant', 'bypass', false)"
        )
        connection.commit()

        refuse_unknown_stamp(connection)

        # The check above runs two SELECTs, which open a transaction on this
        # connection. Close it before alembic starts its own: with a
        # transaction already open, alembic's begin_transaction() nests inside
        # it as a savepoint and the outer transaction is never committed, so
        # the migrations run and the connection rolls them all back on close.
        connection.commit()

        context.configure(
            connection=connection, target_metadata=target_metadata
        )

        with context.begin_transaction():
            context.run_migrations()


if context.is_offline_mode():
    run_migrations_offline()
else:
    run_migrations_online()