# app/core/module_gate.py
"""
Module: Module Gate
Context: Core Architecture

The one dependency that closes a module's routes for a workspace that does not
have it.

It answers 404, not 403. A 403 says "this exists and you may not have it", which
tells someone walking the API that a workspace is a full CRM with a pipeline
switched off. A 404 says the same thing any other absent route says, and it is
what the product means: this workspace does not have deals.

The gate runs after authentication, so the tenant is the caller's own and never
something the request supplied.
"""

from fastapi import Depends, HTTPException, status
from sqlalchemy.orm import Session

from app.authentication.deps import get_current_user
from app.core.modules import label
from app.database import get_db
from app.models import User
from app.services.module_service import is_enabled


class ModuleGate:
    """Dependency that refuses a route group when the module is off."""

    def __init__(self, module: str):
        self.module = module

    async def __call__(
        self,
        user: User = Depends(get_current_user),
        db: Session = Depends(get_db),
    ) -> User:
        if not is_enabled(db, user.tenant_id, self.module):
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail=f"This workspace does not have the {label(self.module)} module.",
            )
        return user


def require_module(module: str) -> ModuleGate:
    """Usage: dependencies=[Depends(require_module("deals"))]."""
    return ModuleGate(module)
