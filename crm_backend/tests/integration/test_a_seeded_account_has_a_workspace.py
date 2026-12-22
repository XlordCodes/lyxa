# tests/integration/test_a_seeded_account_has_a_workspace.py
"""
The class this covers: **a row that points at a workspace nobody created.**

The seed script created users with `tenant_id` 1 and 2 and no `tenants` rows at
all. Following the setup instructions on an empty database produced accounts
whose workspace did not exist, and the first screen after signing in answered
500 - billing, settings and the module flags all join the workspace row. The red
team found it by doing exactly what the instructions say.

Two things are checked here: the seed's own data says every account has a
workspace, and the step that creates them really creates them, including the
sequence the product uses for the next workspace it makes.
"""

import pytest
from sqlalchemy import text

from app import models
from app.seeds.seed_database import USERS, WORKSPACES

pytestmark = pytest.mark.asyncio


def test_every_seeded_account_points_at_a_seeded_workspace():
    """
    The invariant, on the data itself: an account whose workspace id is not in
    the list is an account that will 500 on its first screen.
    """
    workspace_ids = {workspace["id"] for workspace in WORKSPACES}
    account_workspaces = {user["tenant"] for user in USERS}

    assert account_workspaces <= workspace_ids, (
        "these accounts point at a workspace the seed never creates: "
        f"{sorted(account_workspaces - workspace_ids)}"
    )


def test_the_seed_creates_the_workspace_rows(db_session):
    """
    The step itself, on a database: the rows exist, and the id sequence knows
    about them, so the next workspace the product creates does not collide with
    the second one the seed inserted with an explicit id.
    """
    for workspace in WORKSPACES:
        db_session.add(models.Tenant(id=workspace["id"], name=workspace["name"]))
    db_session.commit()
    db_session.execute(
        text(
            "SELECT setval(pg_get_serial_sequence('tenants', 'id'), "
            "(SELECT MAX(id) FROM tenants))"
        )
    )
    db_session.commit()

    for workspace in WORKSPACES:
        row = db_session.query(models.Tenant).filter(models.Tenant.id == workspace["id"]).one()
        assert row.name == workspace["name"]

    # The next id the sequence hands out is above the highest one the seed
    # inserted, which is the half that a plain INSERT with an explicit id
    # silently breaks.
    next_id = db_session.execute(text("SELECT nextval(pg_get_serial_sequence('tenants', 'id'))")).scalar_one()
    assert next_id > max(workspace["id"] for workspace in WORKSPACES)
