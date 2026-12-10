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


def require_role(roles: Union[str, List[str]]) -> RoleChecker:
    """
    Dependency factory that allows only the given role names.

    Usage: Depends(require_role(["admin", "manager"]))
    """
    return RoleChecker(roles)


def require_admin() -> RoleChecker:
    """Short-hand for admin-only routes."""
    return RoleChecker(["admin"])
