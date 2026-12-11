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
from app.models.auth import User, Role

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

    def assign_role_by_name(self, user_id: int, role_name: str, tenant_id: int | None) -> User:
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
        role = self.role_repo.get_by_name(role_name, tenant_id=tenant_id)
        if not role:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail=f"Role '{role_name}' not found."
            )

        # 2. Assign Role. The repo resolves the user inside the same workspace,
        # so an id from another workspace reads as "not found" here.
        updated_user = self.role_repo.assign_role_to_user(user_id, role.id, tenant_id)
        
        if not updated_user:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail=f"User with ID {user_id} not found."
            )

        return updated_user

