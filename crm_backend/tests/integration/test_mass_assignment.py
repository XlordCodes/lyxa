# tests/integration/test_mass_assignment.py
"""
A client cannot move a record to another workspace, or give itself a role.

The audit's case: PATCH a record with extra fields and read it back, then try
the same fields as query parameters, because one path often bypasses the schema.
Tenancy comes from the token, never from the body, and a role is a grant the
workspace makes rather than a field a request can set.
"""

import uuid

import pytest
from httpx import AsyncClient

from app.models.crm import Contact

pytestmark = pytest.mark.asyncio


async def _a_contact(client: AsyncClient, auth_headers) -> int:
    res = await client.post(
        "/v1/api/contacts",
        json={
            "name": "Mass Assignment",
            "email": f"mass_{uuid.uuid4().hex[:8]}@example.com",
            "phone": f"+1555{uuid.uuid4().int % 10_000_000:07d}",
        },
        headers=auth_headers,
    )
    assert res.status_code == 201, res.text
    return res.json()["id"]


async def test_a_body_cannot_change_the_workspace_or_the_owner(
    client: AsyncClient, auth_headers, db_session, test_user
):
    contact_id = await _a_contact(client, auth_headers)
    before = db_session.query(Contact).filter(Contact.id == contact_id).one()
    tenant_id, owner_id = before.tenant_id, before.owner_id

    res = await client.put(
        f"/v1/api/contacts/{contact_id}",
        json={
            "name": "Renamed",
            "tenant_id": tenant_id + 999,
            "owner_id": owner_id + 999,
            "role_id": 1,
            "role": "admin",
        },
        headers=auth_headers,
    )

    # The request may be accepted (extra fields are ignored) or refused, but the
    # row must not have moved.
    assert res.status_code in (200, 422), res.text
    db_session.expire_all()
    after = db_session.query(Contact).filter(Contact.id == contact_id).one()
    assert after.tenant_id == tenant_id
    assert after.owner_id == owner_id
    if res.status_code == 200:
        assert after.name == "Renamed"


async def test_query_parameters_cannot_change_the_workspace_either(
    client: AsyncClient, auth_headers, db_session
):
    contact_id = await _a_contact(client, auth_headers)
    before = db_session.query(Contact).filter(Contact.id == contact_id).one()
    tenant_id = before.tenant_id

    res = await client.put(
        f"/v1/api/contacts/{contact_id}?tenant_id={tenant_id + 999}&owner_id=1",
        json={"name": "Renamed By Query"},
        headers=auth_headers,
    )

    assert res.status_code in (200, 422), res.text
    db_session.expire_all()
    after = db_session.query(Contact).filter(Contact.id == contact_id).one()
    assert after.tenant_id == tenant_id


async def test_creating_a_contact_cannot_name_a_workspace(
    client: AsyncClient, auth_headers, db_session, test_user
):
    res = await client.post(
        "/v1/api/contacts",
        json={
            "name": "Wrong Workspace",
            "email": f"wrong_{uuid.uuid4().hex[:8]}@example.com",
            "tenant_id": test_user.tenant_id + 999,
            "owner_id": test_user.id + 999,
        },
        headers=auth_headers,
    )

    assert res.status_code == 201, res.text
    created = db_session.query(Contact).filter(Contact.id == res.json()["id"]).one()
    assert created.tenant_id == test_user.tenant_id
    assert created.owner_id == test_user.id
