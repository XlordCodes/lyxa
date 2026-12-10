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
from typing import Dict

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
