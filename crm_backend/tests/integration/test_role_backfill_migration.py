# tests/integration/test_role_backfill_migration.py
"""
Module: Role Backfill Migration Test
Context: Pod B - Module 4 (RBAC & Security)

Revision 0003 gives every existing workspace the three roles and moves users off
the retired names. Without it, a workspace created before the role checks landed
would deploy read-only: its users could sign in and look, and every write would
403.

These tests build a workspace the way the old code left it and run the migration
body against it, twice.
"""

import importlib.util
import uuid
from pathlib import Path

import pytest
from sqlalchemy import text

from app.core.roles import ALL_ROLES, ROLE_ADMIN, ROLE_MEMBER
from app.authentication.hashing import hash_password
from app.models.auth import Role, User
from app.models.tenant import Tenant


def _load_migration():
    path = Path(__file__).resolve().parents[2] / "alembic" / "versions" / "0003_roles_backfill.py"
    spec = importlib.util.spec_from_file_location("migration_0003", path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


@pytest.fixture
def legacy_workspace(db_session):
    """
    A workspace as the old code left it: a tenant-scoped admin, a manager and a
    staff user, plus one user with no role at all.
    """
    tenant = Tenant(name=f"Legacy {uuid.uuid4().hex[:6]}")
    db_session.add(tenant)
    db_session.commit()
    db_session.refresh(tenant)

    admin_role = Role(name="admin", tenant_id=tenant.id)
    manager_role = Role(name="manager", tenant_id=tenant.id)
    staff_role = Role(name="staff", tenant_id=tenant.id)
    db_session.add_all([admin_role, manager_role, staff_role])
    db_session.commit()

    def _user(role, label):
        user = User(
            email=f"{label}_{uuid.uuid4().hex[:8]}@example.com",
            hashed_password=hash_password("SecurePass123!"),
            name=label,
            tenant_id=tenant.id,
            role_id=role.id if role is not None else None,
        )
        db_session.add(user)
        db_session.commit()
        db_session.refresh(user)
        return user

    return {
        "tenant": tenant,
        "admin": _user(admin_role, "legacy_admin"),
        "manager": _user(manager_role, "legacy_manager"),
        "staff": _user(staff_role, "legacy_staff"),
        "roleless": _user(None, "legacy_roleless"),
    }


def test_backfill_seeds_roles_and_maps_retired_names(db_session, legacy_workspace):
    migration = _load_migration()
    tenant = legacy_workspace["tenant"]

    migration.backfill(db_session.connection())

    roles = {
        role.name: role
        for role in db_session.query(Role).filter(Role.tenant_id == tenant.id).all()
    }
    assert sorted(roles) == sorted(ALL_ROLES)

    for label in ("manager", "staff", "roleless"):
        db_session.refresh(legacy_workspace[label])
        assert legacy_workspace[label].role_id == roles[ROLE_MEMBER].id, (
            f"{label} was not mapped onto the workspace's member role"
        )

    db_session.refresh(legacy_workspace["admin"])
    assert legacy_workspace["admin"].role_id == roles[ROLE_ADMIN].id


def test_backfill_removes_the_retired_role_rows(db_session, legacy_workspace):
    migration = _load_migration()
    migration.backfill(db_session.connection())

    names = {
        role.name
        for role in db_session.query(Role)
        .filter(Role.tenant_id == legacy_workspace["tenant"].id)
        .all()
    }
    assert "manager" not in names
    assert "staff" not in names


def test_backfill_is_safe_to_run_twice(db_session, legacy_workspace):
    migration = _load_migration()
    tenant = legacy_workspace["tenant"]

    migration.backfill(db_session.connection())
    first = {
        role.name: role.id
        for role in db_session.query(Role).filter(Role.tenant_id == tenant.id).all()
    }
    second_summary = migration.backfill(db_session.connection())

    second = {
        role.name: role.id
        for role in db_session.query(Role).filter(Role.tenant_id == tenant.id).all()
    }
    assert first == second
    assert second_summary["roles_created"] == 0
    assert second_summary["users_mapped"] == 0
    assert second_summary["retired_roles_removed"] == 0


def test_backfill_leaves_a_workspace_that_already_has_the_three_alone(db_session):
    migration = _load_migration()
    tenant = Tenant(name=f"Current {uuid.uuid4().hex[:6]}")
    db_session.add(tenant)
    db_session.commit()
    db_session.refresh(tenant)

    existing = {}
    for name in ALL_ROLES:
        role = Role(name=name, tenant_id=tenant.id, description="already here")
        db_session.add(role)
        db_session.commit()
        db_session.refresh(role)
        existing[name] = role.id

    summary = migration.backfill(db_session.connection())

    after = {
        role.name: role.id
        for role in db_session.query(Role).filter(Role.tenant_id == tenant.id).all()
    }
    # The summary counts the whole database, and other workspaces in it may
    # still need seeding; what matters here is that this one is untouched.
    assert after == existing
    assert len(after) == len(ALL_ROLES)
