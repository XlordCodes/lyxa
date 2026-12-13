"""
The refusal that keeps the tenant policies from being decorative.

A superuser, or any role with BYPASSRLS, is let past row level security without
an error and without a log line. The app therefore asks the database which role
it got and refuses to start when the answer means isolation is off. These tests
point that check at the roles that exist here rather than trusting the sentence.
"""
import pytest
from sqlalchemy import text

from app.core.config import Settings
from app.core.db_role import assert_safe_db_role, unsafe_role_message
from app.database import engine


def test_the_connection_this_suite_uses_is_refused():
    """The suite connects as the owner, which is a superuser: the check must say so."""
    with engine.connect() as connection:
        problem = unsafe_role_message(connection)
        assert problem is not None, "a superuser connection was reported as safe"
        assert "Refusing to start" in problem
        assert "superuser" in problem
        # It has to name the role it found, or the operator cannot act on it.
        role = connection.execute(text("SELECT current_user")).scalar()
        assert f"'{role}'" in problem
        assert "ops/init-app-role.sh" in problem


def test_the_refusal_raises_and_stops_startup():
    with engine.connect() as connection:
        with pytest.raises(RuntimeError) as refused:
            assert_safe_db_role(connection)
    assert "Refusing to start" in str(refused.value)


def test_a_role_that_cannot_bypass_rls_passes():
    """
    A plain login role is reported safe. SET ROLE is enough: current_user is what
    the check reads, and it is the same value the app's own connection reports.
    """
    with engine.connect() as connection:
        connection.execute(
            text(
                """
                DO $$
                BEGIN
                    IF NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'rls_probe_safe') THEN
                        CREATE ROLE rls_probe_safe NOLOGIN NOSUPERUSER NOBYPASSRLS;
                    END IF;
                END
                $$;
                """
            )
        )
        connection.execute(text("SET ROLE rls_probe_safe"))
        assert unsafe_role_message(connection) is None
        connection.execute(text("RESET ROLE"))


def test_the_check_is_on_by_default():
    """An operator has to opt out of this, never into it."""
    assert Settings.model_fields["ENFORCE_DB_ROLE_SAFETY"].default is True
