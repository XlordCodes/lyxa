# app/services/module_service.py
"""
Module: Module Service
Context: Core Architecture

Reading and changing which modules a workspace has.

The default is the important part. A workspace with no rows has every module,
because that is what every workspace had before this table existed; a workspace
only loses a feature when someone has decided it does not want one. Reading is
therefore "the registry minus what is explicitly switched off", not "the rows
that exist".

Changing a module writes one row per (workspace, module) and is idempotent: the
same choice twice leaves one row, so a double-clicked toggle cannot produce two
decisions that disagree.
"""

import logging
from typing import Dict, List, Set

from sqlalchemy.orm import Session

from app.core.modules import MODULES, MODULE_NAMES, MODULES_BY_NAME, PROFILES, is_known
from app.models.workspace_module import WorkspaceModule

logger = logging.getLogger(__name__)


class UnknownModule(ValueError):
    """A module name that is not in the registry."""


class UnknownProfile(ValueError):
    """A profile name that is not one of the starting points."""


def disabled_modules(db: Session, tenant_id: int) -> Set[str]:
    """The modules this workspace has explicitly switched off."""
    rows = (
        db.query(WorkspaceModule.module)
        .filter(WorkspaceModule.tenant_id == tenant_id, WorkspaceModule.enabled.is_(False))
        .all()
    )
    return {row[0] for row in rows}


def enabled_modules(db: Session, tenant_id: int) -> Set[str]:
    """Every module this workspace has. No rows means all of them."""
    return set(MODULE_NAMES) - disabled_modules(db, tenant_id)


def is_enabled(db: Session, tenant_id: int, module: str) -> bool:
    """Whether this workspace has the module on. An unknown name is answered as off."""
    if not is_known(module):
        # An unknown module cannot be switched on by a workspace, and a route
        # naming one is a bug: refuse rather than guess.
        return False
    return module in enabled_modules(db, tenant_id)


def describe(db: Session, tenant_id: int) -> List[Dict[str, object]]:
    """The registry with this workspace's answer, for the settings screen."""
    disabled = disabled_modules(db, tenant_id)
    return [
        {
            "name": module.name,
            "label": module.label,
            "description": module.description,
            "enabled": module.name not in disabled,
        }
        for module in MODULES
    ]


def _upsert(db: Session, tenant_id: int, module: str, enabled: bool, user_id) -> WorkspaceModule:
    row = (
        db.query(WorkspaceModule)
        .filter(WorkspaceModule.tenant_id == tenant_id, WorkspaceModule.module == module)
        .first()
    )
    if row is None:
        row = WorkspaceModule(
            tenant_id=tenant_id, module=module, enabled=enabled, updated_by=user_id
        )
        db.add(row)
    else:
        row.enabled = enabled
        row.updated_by = user_id
    return row


def set_module(
    db: Session, tenant_id: int, module: str, enabled: bool, user_id=None
) -> List[Dict[str, object]]:
    """Switch one module on or off, and return the workspace's new list."""
    if not is_known(module):
        raise UnknownModule(module)

    _upsert(db, tenant_id, module, enabled, user_id)
    db.commit()

    logger.info(
        "Workspace %s turned module '%s' %s", tenant_id, module, "on" if enabled else "off"
    )
    return describe(db, tenant_id)


def apply_profile(
    db: Session, tenant_id: int, profile: str, user_id=None
) -> List[Dict[str, object]]:
    """
    Start from a shape instead of from an empty list.

    A profile writes every module, on or off, so the workspace's state is the
    profile's and not a merge with whatever it had before. Anything the profile
    does not name is switched on, because a module that is not in a profile is
    one the profile has no opinion about and the default is on.
    """
    if profile not in PROFILES:
        raise UnknownProfile(profile)

    spec = PROFILES[profile]
    enabled = set(spec["enabled"])
    disabled = set(spec["disabled"])

    for name in MODULE_NAMES:
        _upsert(db, tenant_id, name, name in enabled and name not in disabled, user_id)
    db.commit()

    logger.info("Workspace %s applied the '%s' profile", tenant_id, profile)
    return describe(db, tenant_id)


def module_or_404_name(module: str) -> str:
    """The module's label, for the message a refused request gets."""
    return MODULES_BY_NAME[module].label
