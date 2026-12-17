# app/services/rbac_service.py
"""
Module: RBAC Service
Context: Pod B - Module 4 (Security)

Business logic for Role-Based Access Control.
Handles role assignment validation and permission enforcement.
"""

from typing import List, Union, Optional
from sqlalchemy.orm import Session
from fastapi import HTTPException, status

from app.repos.role_repo import RoleRepo
from app.services.audit_service import AuditService
from app.models.auth import User, Role
from app.core.roles import ROLE_ADMIN

class RBACService:
    """
    Service for managing user roles and enforcing access control policies.
    """
    def __init__(self, db: Session, role_repo_cls=RoleRepo):
        """
        Initialize the service with a database session and repository class.
        Dependency injection of the repository class allows for easier testing.
        
        Args:
            db (Session): The active database session.
            role_repo_cls (Type[RoleRepo]): The repository class to use.
        """
        self.db = db
        self.role_repo = role_repo_cls(db)

    def assign_role_by_name(
        self,
        user_id: int,
        role_name: str,
        tenant_id: int | None,
        actor_id: int | None = None,
    ) -> User:
        """
        Assigns a role to a user based on the role's name, scoped to tenant.
        
        Args:
            user_id (int): The ID of the user to update.
            role_name (str): The name of the role (e.g., 'admin', 'editor').
            tenant_id (int): The workspace the caller is acting as. Required:
                a role is a workspace-scoped grant, and without a workspace
                there is nothing to scope either the role or the user to.
            
        Returns:
            User: The updated User object.
            
        Raises:
            HTTPException(400): If no workspace was supplied.
            HTTPException(404): If the role name does not exist in that workspace.
            HTTPException(404): If the user does not exist in that workspace.
        """
        if tenant_id is None:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="Role assignment requires a workspace.",
            )

        # 1. Lookup Role scoped to tenant
        previous_role_name = self._role_name_of(user_id, tenant_id)
        role = self.role_repo.get_by_name(role_name, tenant_id=tenant_id)
        if not role:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail=f"Role '{role_name}' not found."
            )

        # 1b. A workspace with no admin cannot be repaired from inside it: no
        # admin means no invites, no role changes, no settings, and the person
        # who did it loses their own access on the next request. So the change
        # that would leave zero admins is refused here, in the service, rather
        # than only in the screen - and the sentence says what to do instead.
        if previous_role_name == ROLE_ADMIN and role_name != ROLE_ADMIN:
            if self._admin_count(tenant_id) <= 1:
                raise HTTPException(
                    status_code=status.HTTP_409_CONFLICT,
                    detail="This is the only admin in the workspace. Make someone else "
                    "an admin before you change your own role.",
                )

        # 2. Assign Role. The repo resolves the user inside the same workspace,
        # so an id from another workspace reads as "not found" here.
        updated_user = self.role_repo.assign_role_to_user(user_id, role.id, tenant_id)

        if not updated_user:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail=f"User with ID {user_id} not found."
            )

        # 3. A role change ends the sessions that were opened under the old one.
        #    The version is bumped before the commit below, so the role and the
        #    version land together.
        updated_user.token_version = (updated_user.token_version or 0) + 1

        # 4. Record it. A role is a grant of authority, and the workspace's own
        # audit trail is the only place its owner can see who handed it out:
        # without this row the change exists nowhere they can read. The old role
        # name is captured here because after the commit there is no old value
        # left to look up.
        AuditService(self.db).log_event(
            actor_id=actor_id,
            entity="User",
            entity_id=user_id,
            action="update",
            changes={
                "role": {"old": previous_role_name, "new": role_name},
            },
            tenant_id=tenant_id,
        )
        self.db.commit()

        return updated_user

    def _admin_count(self, tenant_id: int) -> int:
        """How many admins the workspace has, counted now rather than cached."""
        return (
            self.db.query(User)
            .join(Role, Role.id == User.role_id)
            .filter(User.tenant_id == tenant_id, Role.name == ROLE_ADMIN)
            .count()
        )

    def _role_name_of(self, user_id: int, tenant_id: int) -> Optional[str]:
        """
        The role a user holds now, or None when they hold none.

        Read before the assignment so the audit row can say what changed rather
        than only what it became.
        """
        user = (
            self.db.query(User)
            .filter(User.id == user_id, User.tenant_id == tenant_id)
            .first()
        )
        if not user or not user.role:
            return None
        return user.role.name
