# tests/integration/test_an_audit_row_survives_its_request.py
"""
An audit row and the change it describes are one unit, and it is committed.

The request session is closed without a commit, so anything written after the
last commit is rolled back. A repo that commits inside itself makes every audit
row written after it decorative: five successful deal writes left zero rows in
the trail while the changes persisted, and the export guard's record had never
been written at all.

These read the audit table back through a second connection, because a test that
shares a transaction with the code under test cannot tell a committed row from a
flushed one - it passed with the commit removed.
"""

import uuid

import pytest
from sqlalchemy import text
from sqlalchemy.orm import Session

from app.core.roles import ROLE_ADMIN
from app.models.auth import User
from app.models.crm import Lead
from app.authentication.hashing import hash_password

pytestmark = pytest.mark.asyncio


def _workspace_and_admin(session: Session, tenant_id: int) -> User:
    """A committed workspace and admin, because this session really commits."""
    session.execute(
        text(
            "INSERT INTO tenants (id, name, currency, created_at) "
            "VALUES (:id, :name, 'INR', now()) ON CONFLICT (id) DO NOTHING"
        ),
        {"id": tenant_id, "name": f"Audit Workspace {tenant_id}"},
    )
    # Roles are per workspace: a workspace with no roles has no admin.
    role_id = session.execute(
        text(
            "INSERT INTO roles (tenant_id, name, description) "
            "VALUES (:tenant, :name, 'Owner of the workspace') "
            "ON CONFLICT (tenant_id, name) DO UPDATE SET name = EXCLUDED.name "
            "RETURNING id"
        ),
        {"tenant": tenant_id, "name": ROLE_ADMIN},
    ).scalar()
    user = User(
        email=f"audit_{uuid.uuid4().hex[:8]}@example.com",
        hashed_password=hash_password("SecurePass123!"),
        name="Audit Admin",
        tenant_id=tenant_id,
        role_id=role_id,
    )
    session.add(user)
    session.commit()
    session.refresh(user)
    return user


async def _headers(client, user: User) -> dict:
    """A real login, the way the product mints a token."""
    response = await client.post(
        "/v1/api/auth/token",
        data={"username": user.email, "password": "SecurePass123!"},
    )
    assert response.status_code == 200, response.text
    return {"Authorization": f"Bearer {response.json()['access_token']}"}


def _lead(session: Session, tenant_id: int, owner_id: int) -> Lead:
    lead = Lead(
        tenant_id=tenant_id,
        name=f"Audit Buyer {uuid.uuid4().hex[:4]}",
        owner_id=owner_id,
        status="new",
    )
    session.add(lead)
    session.commit()
    session.refresh(lead)
    return lead


async def _deal(client, headers: dict, lead_id: int) -> dict:
    response = await client.post(
        "/v1/api/deals/", json={"lead_id": lead_id, "value_cents": 1000, "stage": "new"}, headers=headers
    )
    assert response.status_code in (200, 201), response.text
    return response.json()


async def test_a_deal_update_is_committed(committing_client, fresh_session):
    client, session = committing_client
    user = _workspace_and_admin(session, 9001)
    lead = _lead(session, user.tenant_id, user.id)
    deal = await _deal(client, (await _headers(client, user)), lead.id)

    changed = await client.patch(
        f"/v1/api/deals/{deal['id']}", json={"value_cents": 424242}, headers=(await _headers(client, user))
    )
    assert changed.status_code == 200, changed.text

    reader = fresh_session()
    rows = reader.execute(
        text(
            "SELECT action, changes FROM audit_logs "
            "WHERE entity = 'Deal' AND entity_id = :deal ORDER BY id"
        ),
        {"deal": deal["id"]},
    ).all()
    actions = [row[0] for row in rows]
    assert "update" in actions, f"another connection cannot see the change's row: {actions}"
    update = next(row for row in rows if row[0] == "update")
    assert update[1]["value_cents"] == {"old": 1000, "new": 424242}


async def test_a_reopen_is_committed(committing_client, fresh_session):
    client, session = committing_client
    user = _workspace_and_admin(session, 9002)
    lead = _lead(session, user.tenant_id, user.id)
    deal = await _deal(client, (await _headers(client, user)), lead.id)
    await client.patch(f"/v1/api/deals/{deal['id']}", json={"stage": "won"}, headers=(await _headers(client, user)))

    reopened = await client.post(
        f"/v1/api/deals/{deal['id']}/reopen", json={"stage": "negotiation"}, headers=(await _headers(client, user))
    )
    assert reopened.status_code == 200, reopened.text

    reader = fresh_session()
    actions = [
        row[0]
        for row in reader.execute(
            text("SELECT action FROM audit_logs WHERE entity = 'Deal' AND entity_id = :deal ORDER BY id"),
            {"deal": deal["id"]},
        ).all()
    ]
    assert "reopen" in actions, f"another connection cannot see the reopen: {actions}"


async def test_an_export_is_committed(committing_client, fresh_session):
    client, session = committing_client
    user = _workspace_and_admin(session, 9003)

    started = await client.post(
        "/v1/api/exports/jobs", json={"kind": "contacts", "filters": {}}, headers=(await _headers(client, user))
    )
    assert started.status_code == 201, started.text

    reader = fresh_session()
    rows = reader.execute(
        text(
            "SELECT action, changes FROM audit_logs "
            "WHERE entity = 'Export' AND tenant_id = :tenant ORDER BY id DESC"
        ),
        {"tenant": user.tenant_id},
    ).all()
    assert rows, "another connection cannot see the export row at all"
    assert rows[0][1]["dataset"] == "contacts", rows[0][1]
