# tests/integration/test_an_audit_row_survives_its_request.py
"""
An audit row and the change it describes are one unit, and it is committed.

Coverage: one write path per audited entity, listed in CASES below. An entity
with no write path through the API is in NOT_WRITABLE with the reason, so the
table is the list rather than a comment about one.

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
from typing import Any, Awaitable, Callable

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




async def _deal_update(client, headers, ctx):
    lead = _lead(ctx["session"], ctx["user"].tenant_id, ctx["user"].id)
    deal = await _deal(client, headers, lead.id)
    response = await client.patch(
        f"/v1/api/deals/{deal['id']}", json={"value_cents": 424242}, headers=headers
    )
    assert response.status_code == 200, response.text
    return {"id": deal["id"], "tenant": ctx["user"].tenant_id}


async def _deal_reopen(client, headers, ctx):
    lead = _lead(ctx["session"], ctx["user"].tenant_id, ctx["user"].id)
    deal = await _deal(client, headers, lead.id)
    await client.patch(f"/v1/api/deals/{deal['id']}", json={"stage": "won"}, headers=headers)
    response = await client.post(
        f"/v1/api/deals/{deal['id']}/reopen", json={"stage": "negotiation"}, headers=headers
    )
    assert response.status_code == 200, response.text
    return {"id": deal["id"], "tenant": ctx["user"].tenant_id}


async def _export(client, headers, ctx):
    response = await client.post(
        "/v1/api/exports/jobs", json={"kind": "contacts", "filters": {}}, headers=headers
    )
    assert response.status_code == 201, response.text
    return {"id": 0, "tenant": ctx["user"].tenant_id}


async def _contact_create(client, headers, ctx):
    response = await client.post(
        "/v1/api/contacts",
        json={"name": f"Trail {uuid.uuid4().hex[:4]}", "email": f"{uuid.uuid4().hex[:8]}@t.com"},
        headers=headers,
    )
    assert response.status_code in (200, 201), response.text
    return {"id": response.json()["id"], "tenant": ctx["user"].tenant_id}


async def _lead_create(client, headers, ctx):
    response = await client.post(
        "/v1/api/leads/",
        json={"name": f"Trail Lead {uuid.uuid4().hex[:4]}"},
        headers=headers,
    )
    assert response.status_code in (200, 201), response.text
    return {"id": response.json()["id"], "tenant": ctx["user"].tenant_id}


async def _role_create(client, headers, ctx):
    # These tests commit, so their rows survive the run: start from a workspace
    # that does not already have the role.
    ctx["session"].execute(
        text("DELETE FROM roles WHERE tenant_id = :tenant AND name = 'viewer'"),
        {"tenant": ctx["user"].tenant_id},
    )
    ctx["session"].commit()
    response = await client.post(
        "/v1/api/roles/", json={"name": "viewer"}, headers=headers
    )
    assert response.status_code in (200, 201), response.text
    return {"id": response.json()["id"], "tenant": ctx["user"].tenant_id}


async def _task_create(client, headers, ctx):
    response = await client.post(
        "/v1/api/tasks", json={"title": f"Trail task {uuid.uuid4().hex[:4]}"}, headers=headers
    )
    assert response.status_code in (200, 201), response.text
    return {"id": response.json()["id"], "tenant": ctx["user"].tenant_id}


async def _product_create(client, headers, ctx):
    response = await client.post(
        "/v1/api/inventory/products",
        json={
            "name": f"Trail product {uuid.uuid4().hex[:4]}",
            "sku": f"TR-{uuid.uuid4().hex[:6]}",
            "price": "100.00",
        },
        headers=headers,
    )
    assert response.status_code in (200, 201), response.text
    return {"id": response.json()["id"], "tenant": ctx["user"].tenant_id}


#: (entity, action, write path). Adding an audited entity means adding its row
#: here, so the gap is visible in the diff rather than in production.
CASES = [
    ("Deal", "update", _deal_update),
    ("Deal", "reopen", _deal_reopen),
    ("Export", "export", _export),
    ("Contact", "create", _contact_create),
    ("Lead", "create", _lead_create),
    ("Role", "create", _role_create),
    ("Task", "create", _task_create),
    ("Product", "create", _product_create),
]

#: Entities the trail records that are NOT measured here, with the reason. None
#: of these is claimed as covered by something else: where another test writes
#: the entity, it reads back through the same transaction and so cannot see a
#: commit either.
NOT_MEASURED = {
    "Tenant": "created by registration, before there is a workspace to audit into",
    "User": "created by registration; the role-change path is a PATCH on /roles/users",
    "Quote": "no create path wired into this table yet",
    "Invoice": "no create route in this build: invoices are issued from a quote or a schedule",
    "InvoiceSchedule": "no create path wired into this table yet",
    "Company": "no create path wired into this table yet",
}

#: Kept for the parametrisation to stay readable when a row is skipped.
NOT_WRITABLE = NOT_MEASURED


@pytest.mark.parametrize(
    "entity,action,write",
    CASES,
    ids=[f"{entity}-{action}" for entity, action, _ in CASES],
)
async def test_the_write_is_committed_and_readable_by_another_connection(
    committing_client, fresh_session, entity, action, write
):
    """
    One row per audited entity, read back from a second connection.

    These tests commit for real, so their rows stay in the test database after
    the run. They are not isolated by a rollback the way the rest of the suite is
    - each case uses its own tenant id, which is enough to keep them from
    colliding with each other or with the fixtures.
    """
    client, session = committing_client
    tenant_id = 9100 + CASES.index((entity, action, write))
    user = _workspace_and_admin(session, tenant_id)
    headers = await _headers(client, user)

    written = await write(client, headers, {"session": session, "user": user})

    reader = fresh_session()
    rows = reader.execute(
        text(
            "SELECT action FROM audit_logs WHERE entity = :entity AND tenant_id = :tenant"
            + (" AND entity_id = :id" if entity != "Export" else "")
            + " ORDER BY id"
        ),
        {"entity": entity, "tenant": written["tenant"], **({"id": written["id"]} if entity != "Export" else {})},
    ).all()
    actions = [row[0] for row in rows]
    assert action in actions, f"no committed {entity} {action} row: {actions}"
