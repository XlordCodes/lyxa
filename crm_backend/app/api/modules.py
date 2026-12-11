# app/api/modules.py
"""
Module: Modules API
Context: Core Architecture

What this workspace uses, and how to change it.

Reading is open to every role: a viewer needs to know why the pipeline is not in
their sidebar. Changing is admin-only, for the same reason workspace settings
are: a member switching off finance would take invoices away from everyone.
"""

from typing import List, Literal

from fastapi import APIRouter, Depends, HTTPException, status
from pydantic import BaseModel
from sqlalchemy.orm import Session

from app.core.modules import MODULES, MODULE_NAMES, PROFILES, is_known
from app.core.permissions import require_admin, require_viewer
from app.database import get_db
from app.models import User
from app.services.module_service import (
    UnknownModule,
    UnknownProfile,
    apply_profile,
    describe,
    set_module,
)

router = APIRouter()


class ModuleOut(BaseModel):
    name: str
    label: str
    description: str
    enabled: bool


class ProfileOut(BaseModel):
    name: str
    label: str
    description: str


class ModulesOut(BaseModel):
    modules: List[ModuleOut]
    profiles: List[ProfileOut]


class ModuleUpdate(BaseModel):
    enabled: bool


class ProfileApply(BaseModel):
    profile: Literal["full", "retail"]


def _payload(db: Session, tenant_id: int) -> ModulesOut:
    return ModulesOut(
        modules=[ModuleOut(**row) for row in describe(db, tenant_id)],
        profiles=[
            ProfileOut(name=name, label=spec["label"], description=spec["description"])
            for name, spec in PROFILES.items()
        ],
    )


@router.get("/modules", response_model=ModulesOut)
def list_modules(
    db: Session = Depends(get_db),
    current_user: User = Depends(require_viewer()),
):
    """
    Every module with this workspace's answer.

    The full registry, not only the enabled ones: the settings screen has to be
    able to offer what is currently off.
    """
    return _payload(db, current_user.tenant_id)


@router.patch("/modules/{module}", response_model=ModulesOut)
def update_module(
    module: str,
    payload: ModuleUpdate,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_admin()),
):
    """
    Switch one module on or off.

    Takes effect on the next request: the gate reads the table every time, so
    nothing is cached in a session or a token.
    """
    if not is_known(module):
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"'{module}' is not a module. The modules are: {', '.join(MODULE_NAMES)}.",
        )
    try:
        set_module(db, current_user.tenant_id, module, payload.enabled, current_user.id)
    except UnknownModule:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Unknown module")
    return _payload(db, current_user.tenant_id)


@router.post("/modules/profile", response_model=ModulesOut)
def apply_module_profile(
    payload: ProfileApply,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_admin()),
):
    """
    Start from a shape: everything, or retail.

    A profile writes every module, so the result is the profile's shape and not
    a merge with whatever the workspace had before.
    """
    try:
        apply_profile(db, current_user.tenant_id, payload.profile, current_user.id)
    except UnknownProfile:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"'{payload.profile}' is not a profile. The profiles are: {', '.join(PROFILES)}.",
        )
    return _payload(db, current_user.tenant_id)
