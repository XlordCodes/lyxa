# app/core/permissions.py
"""
Module: RBAC Permissions
Context: Pod B - Module 4 (Security)

Thin helpers over the one RoleChecker implementation, which lives in
app.authentication.deps. Routers should depend on these; do not define a second
role check anywhere else.
"""

from typing import List, Union

from app.authentication.deps import RoleChecker
from app.core.roles import ROLE_ADMIN, ROLE_MEMBER


def require_role(roles: Union[str, List[str]]) -> RoleChecker:
    """
    Dependency factory that allows only the given role names.

    Usage: Depends(require_role([ROLE_ADMIN, ROLE_MEMBER]))

    Prefer require_admin / require_member / require_viewer; this exists for the
    rare route that needs an unusual combination.
    """
    return RoleChecker(roles)


def require_admin() -> RoleChecker:
    """
    Admin only: users, workspace settings, credentials and billing.
    """
    return RoleChecker([ROLE_ADMIN])


def require_member() -> RoleChecker:
    """
    Writes and operational actions: admin or member. A viewer reads and
    changes nothing, so every write route depends on this and never on
    require_viewer().
    """
    return RoleChecker([ROLE_ADMIN, ROLE_MEMBER])


def require_viewer() -> RoleChecker:
    """
    Reads: any authenticated role, including viewer.

    Any role name is accepted rather than only the three, so an older custom
    role keeps read access and still cannot write.
    """
    return RoleChecker(None)
