"""seed the three workspace roles and map the old names onto them

Revision ID: 0003_roles_backfill
Revises: 0002_sku_per_tenant
Create Date: 2026-12-11

Every route now checks one of three roles (admin, member, viewer), and
registration seeds all three into a new workspace. A workspace created before
that has only the old names - admin, manager, staff - or no roles at all, so its
users would deploy straight into a read-only workspace: they could sign in and
look, and every write would 403.

This migration, which runs as part of `alembic upgrade head`:

1. gives every workspace the three roles, if it is missing any;
2. maps users holding 'manager' or 'staff' onto their workspace's 'member', and
   users with no role at all onto 'member' (they were unrestricted before the
   checks existed, and quietly dropping them to read-only on deploy would be a
   surprise);
3. removes the old role rows once nothing points at them.

It is idempotent: running it twice changes nothing the second time, and it is
safe on a workspace that already has the three roles.
"""

import logging

from alembic import op
from sqlalchemy import text

revision = "0003_roles_backfill"
down_revision = "0002_sku_per_tenant"
branch_labels = None
depends_on = None

logger = logging.getLogger("alembic.runtime.migration")

# The canonical names and descriptions. Kept here as data because a migration
# has to describe the schema as it was at this revision, not import today's
# application code.
WORKSPACE_ROLES = (
    ("admin", "Workspace administrator: users, workspace settings, credentials and billing."),
    ("member", "Member: everything operational - contacts, leads, deals, conversations, campaigns and finance."),
    ("viewer", "Viewer: reads the workspace and changes nothing."),
)

# Role names the application no longer checks.
RETIRED_ROLES = ("manager", "staff")


def backfill(bind) -> dict:
    """
    Run the backfill against a connection or session.

    Returns a small summary so the caller (and the test) can see what happened.
    """
    summary = {"roles_created": 0, "users_mapped": 0, "retired_roles_removed": 0}

    # 1. Every workspace gets the three roles. The union covers a workspace row
    # and a user whose tenant row is missing: either way its users need a role
    # they can actually use.
    for name, description in WORKSPACE_ROLES:
        result = bind.execute(
            text(
                """
                INSERT INTO roles (tenant_id, name, description)
                SELECT workspace_id, :name, :description
                FROM (
                    SELECT id AS workspace_id FROM tenants
                    UNION
                    SELECT DISTINCT tenant_id FROM users WHERE tenant_id IS NOT NULL
                ) AS workspaces
                WHERE NOT EXISTS (
                    SELECT 1 FROM roles
                    WHERE roles.tenant_id = workspaces.workspace_id
                      AND lower(roles.name) = :name
                )
                """
            ),
            {"name": name, "description": description},
        )
        summary["roles_created"] += result.rowcount or 0

    # 2. Old names and missing roles become 'member' in the user's own workspace.
    mapped = bind.execute(
        text(
            """
            UPDATE users
            SET role_id = member.id
            FROM roles AS member
            WHERE member.tenant_id = users.tenant_id
              AND lower(member.name) = 'member'
              AND (
                  users.role_id IS NULL
                  OR users.role_id IN (
                      SELECT id FROM roles WHERE lower(name) IN ('manager', 'staff')
                  )
              )
            """
        )
    )
    summary["users_mapped"] = mapped.rowcount or 0

    # 3. Drop the retired rows, but only once nothing references them.
    retired = bind.execute(
        text(
            """
            DELETE FROM roles
            WHERE lower(name) IN ('manager', 'staff')
              AND NOT EXISTS (SELECT 1 FROM users WHERE users.role_id = roles.id)
            """
        )
    )
    summary["retired_roles_removed"] = retired.rowcount or 0

    return summary


def upgrade() -> None:
    bind = op.get_bind()
    summary = backfill(bind)
    logger.info(
        "Workspace roles backfilled: %s roles created, %s users mapped, %s retired roles removed.",
        summary["roles_created"],
        summary["users_mapped"],
        summary["retired_roles_removed"],
    )


def downgrade() -> None:
    """
    Nothing to undo.

    Reverting would mean deleting the roles the application now requires and
    putting users back on names no route checks. The retired rows are gone and
    their former holders are members; that is not recoverable, and rebuilding it
    would leave the workspace unable to write.
    """
    pass
