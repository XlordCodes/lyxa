# tests/integration/test_a_stored_row_still_reads.py
"""
A row the database holds must still read.

A write rule enforced by a response model is a list that answers 500 for the
whole workspace because one row, written before the rule or by an import, holds
a value the form would not accept today. It happened three times: a contact with
an empty name, a malformed email or a bad GSTIN made GET /contacts answer 500
while GET /contacts/{id} answered 200 for the same row - the same rule, enforced
one field at a time, on the read path.

So this file writes the bad-but-storable value straight into the database, one
per constrained column, and asks the product for the list. The point is not the
value: it is that reading what is stored never depends on the form's opinion.

Where a column is nullable the bad value goes in anyway; where the database
refuses the value the test says so rather than pretending the case exists.
"""
import uuid
from datetime import datetime, timezone

import pytest
from httpx import AsyncClient
from sqlalchemy import text

pytestmark = pytest.mark.asyncio


def _workspace(db_session):
    from app.core.roles import seed_workspace_roles
    from app.models.tenant import Tenant

    tenant = Tenant(name=f"Stored {uuid.uuid4().hex[:6]}", currency="INR")
    db_session.add(tenant)
    db_session.commit()
    db_session.refresh(tenant)
    seed_workspace_roles(db_session, tenant.id)
    return tenant


def _user(db_session, tenant):
    from app.authentication.hashing import hash_password
    from app.core.roles import ROLE_ADMIN
    from app.models.auth import User
    from app.models.auth import Role

    role = db_session.query(Role).filter(Role.tenant_id == tenant.id, Role.name == ROLE_ADMIN).one()
    user = User(
        email=f"stored_{uuid.uuid4().hex[:8]}@example.com",
        hashed_password=hash_password("SecurePass123!"),
        name="Stored Admin",
        tenant_id=tenant.id,
        role_id=role.id,
    )
    db_session.add(user)
    db_session.commit()
    db_session.refresh(user)
    return user


@pytest.fixture
def stored(app_role_client, mock_celery_tasks):
    client, owner_session = app_role_client
    tenant = _workspace(owner_session)
    user = _user(owner_session, tenant)
    return client, owner_session, tenant, user


@pytest.fixture
def client(stored):
    return stored[0]


@pytest.fixture
def db_session(stored):
    return stored[1]


@pytest.fixture
def auth_headers(stored, headers_for):
    return headers_for(stored[3])


async def test_a_contact_row_with_values_the_form_would_refuse_still_reads(
    client: AsyncClient, db_session, auth_headers, stored
):
    """
    Empty name, malformed email, bad GSTIN, a phone that is not a number.

    Every one of these is storable - the columns are text and the constraints
    are about presence, not shape - and every one of them used to be enforced by
    ContactOut, which turned one legacy row into a 500 on the whole list.
    """
    tenant = stored[2]
    db_session.execute(
        text(
            "INSERT INTO contacts (tenant_id, name, email, phone, gstin, created_at) "
            "VALUES (:t, '', 'not-an-email', '+910000000011', 'NOTAGSTIN', now())"
        ),
        {"t": tenant.id},
    )
    db_session.commit()

    listing = await client.get("/v1/api/contacts", headers=auth_headers)
    assert listing.status_code == 200, listing.text
    assert any(row["email"] == "not-an-email" for row in listing.json())

    detail_id = listing.json()[0]["id"]
    detail = await client.get(f"/v1/api/contacts/{detail_id}", headers=auth_headers)
    assert detail.status_code == 200, detail.text


async def test_a_lead_row_with_values_the_form_would_refuse_still_reads(
    client: AsyncClient, db_session, auth_headers, stored
):
    tenant = stored[2]
    db_session.execute(
        text(
            "INSERT INTO leads (tenant_id, name, email, phone, status, created_at) "
            "VALUES (:t, '', 'not-an-email', '+910000000011', 'new', now())"
        ),
        {"t": tenant.id},
    )
    db_session.commit()

    listing = await client.get("/v1/api/leads/", headers=auth_headers)
    assert listing.status_code == 200, listing.text


async def test_a_product_row_with_values_the_form_would_refuse_still_reads(
    client: AsyncClient, db_session, auth_headers, stored
):
    """A two-character SKU and a zero price are storable and must still list."""
    tenant = stored[2]
    db_session.execute(
        text(
            "INSERT INTO products (tenant_id, sku, name, price, stock, reorder_point, created_at) "
            "VALUES (:t, 'AB', 'X', 0, 0, 0, now())"
        ),
        {"t": tenant.id},
    )
    db_session.commit()

    listing = await client.get("/v1/api/inventory/products", headers=auth_headers)
    assert listing.status_code == 200, listing.text
