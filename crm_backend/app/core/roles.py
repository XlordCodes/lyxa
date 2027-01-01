# app/core/roles.py
"""
Module: Workspace Roles
Context: Pod B - Module 4 (RBAC & Security)

The one place the workspace roles are defined.

Three roles, no more:

- **admin** - users, workspace settings, credentials and billing.
- **member** - everything operational: contacts, leads, deals, conversations,
  campaigns, finance, inventory.
- **viewer** - reads the workspace and changes nothing.

Every route names one of them through app.core.permissions. Registration seeds
these three into a new workspace from this list, so the definitions cannot drift
from what the routes actually check. Nothing else should hardcode a role name.
"""

import logging
from typing import Dict, Optional

from sqlalchemy import text
from sqlalchemy.orm import Session

from app.models.auth import Role

logger = logging.getLogger(__name__)

ROLE_ADMIN = "admin"
ROLE_MEMBER = "member"
ROLE_VIEWER = "viewer"

#: (name, description) in the order they should be offered in a picker.
WORKSPACE_ROLES = (
    (
        ROLE_ADMIN,
        "Workspace administrator: users, workspace settings, credentials and billing.",
    ),
    (
        ROLE_MEMBER,
        "Member: everything operational - contacts, leads, deals, conversations, campaigns and finance.",
    ),
    (
        ROLE_VIEWER,
        "Viewer: reads the workspace and changes nothing.",
    ),
)

#: Every role name this application checks. A route that wants all three uses
#: this list; a role outside it is read-only by construction.
ALL_ROLES = tuple(name for name, _ in WORKSPACE_ROLES)

ROLE_DESCRIPTIONS = dict(WORKSPACE_ROLES)

#: The roles that can be given work: a lead to own, a conversation to answer.
#: A viewer reads and changes nothing, so work handed to one sits still.
ROLES_THAT_TAKE_WORK = (ROLE_ADMIN, ROLE_MEMBER)


def takes_work(role_name: Optional[str]) -> bool:
    """Whether this role can be given a lead or a conversation to act on."""
    return (role_name or "").strip().lower() in ROLES_THAT_TAKE_WORK


def seed_workspace_roles(db: Session, tenant_id: int) -> Dict[str, Role]:
    """
    Give a workspace the three roles, and return them by name.

    Idempotent: a role that already exists for this workspace is reused, so this
    is safe to call again for a workspace created before the roles were seeded.
    Callers are responsible for the transaction (registration commits).

    Args:
        db: Active session.
        tenant_id: The workspace to seed.

    Returns:
        dict: role name -> Role, always containing all three names.
    """
    existing = {
        role.name.lower(): role
        for role in db.query(Role).filter(Role.tenant_id == tenant_id).all()
    }

    seeded: Dict[str, Role] = {}
    for name, description in WORKSPACE_ROLES:
        role = existing.get(name)
        if role is None:
            role = Role(name=name, tenant_id=tenant_id, description=description)
            db.add(role)
            db.flush()
        seeded[name] = role

    logger.info("Seeded roles %s for workspace %s", sorted(seeded), tenant_id)
    return seeded

WORKSPACE_ROLES = (
    ("admin", "Workspace administrator: users, workspace settings, credentials and billing."),
    ("member", "Member: everything operational - contacts, leads, deals, conversations, campaigns and finance."),
    ("viewer", "Viewer: reads the workspace and changes nothing."),
)

# Role names the application no longer checks.
RETIRED_ROLES = ("manager", "staff")


def backfill_legacy_roles(bind) -> dict:
    """
    Give every existing workspace the three roles and move users off the retired
    names.

    A database that predates the role checks deployed read-only without this: its
    users could sign in and look, and every write answered 403. The squashed
    baseline builds a fresh schema, which has no workspaces to backfill, so this
    is no longer a migration step - it is a one-off for a legacy database, kept
    here with its tests because the SQL is the same work either way.

    Takes a connection or a session and returns a summary of what it did.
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
