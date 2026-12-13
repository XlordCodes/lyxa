"""
Who the database connection is, and whether that makes the tenant policies real.

Postgres lets a superuser, and any role with BYPASSRLS, past row level security
without an error and without a log line. Every policy the migrations create is
then decorative: the connection can read every workspace's rows, and nothing
anywhere says so. A comment in a compose file is not an enforced fact, so the
application checks the role it actually got and refuses to start when the answer
means isolation is off.
"""
from typing import Optional

from sqlalchemy import text

ROLE_SQL = text(
    """
    SELECT current_user AS role_name,
           r.rolsuper AS is_superuser,
           r.rolbypassrls AS bypasses_rls
    FROM pg_roles r
    WHERE r.rolname = current_user
    """
)

# Named in the refusal so the operator does not have to go looking for the fix.
FIX = (
    "Connect as the application role instead. ops/init-app-role.sh creates it as "
    "NOSUPERUSER NOBYPASSRLS and makes it the owner of every table, so FORCE ROW LEVEL "
    "SECURITY still applies to it; point DATABASE_URL at that role and restart."
)


def unsafe_role_message(connection) -> Optional[str]:
    """
    The refusal sentence for this connection, or None when the role is safe.

    Takes a connection rather than an engine so it can be pointed at any
    database, including a test one, without touching the app's pool.
    """
    row = connection.execute(ROLE_SQL).first()
    if row is None:
        return (
            "Refusing to start: the database did not report a role for this connection, "
            "so row level security cannot be confirmed. " + FIX
        )

    role_name, is_superuser, bypasses_rls = row[0], row[1], row[2]
    reasons = []
    if is_superuser:
        reasons.append("is a superuser")
    if bypasses_rls:
        reasons.append("has BYPASSRLS")
    if not reasons:
        return None

    return (
        f"Refusing to start: the API is connected as role '{role_name}', which "
        f"{' and '.join(reasons)}. Postgres lets that role past every row level security "
        f"policy, so the tenant isolation the migrations create would be decorative and "
        f"this connection could read any workspace's rows. " + FIX
    )


def assert_safe_db_role(connection) -> None:
    """Raise RuntimeError with the refusal sentence when the role can bypass RLS."""
    problem = unsafe_role_message(connection)
    if problem:
        raise RuntimeError(problem)
