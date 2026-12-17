# tests/integration/test_every_list_has_an_order.py
"""
Every list comes back in an order somebody chose.

The quotes screen was in no order at all: reading down it went 0009, 0008, 0011,
0015, 0014... A list whose default order is arbitrary makes someone scroll to
find the quote they just made, and it changes between two runs of the same query.

Newest first, and the id breaks ties: a batch written in one transaction shares a
created_at, and a row written before the column had a default sorts first under
DESC unless it is told not to.
"""

import uuid
from datetime import datetime, timezone

import pytest
from httpx import AsyncClient
from sqlalchemy.orm import Session

from app.models.crm import Contact, Lead
from app.models.quote import Quote

pytestmark = pytest.mark.asyncio


def _contact(db: Session, tenant_id: int, owner_id: int) -> Contact:
    row = Contact(
        tenant_id=tenant_id,
        name=f"Order Buyer {uuid.uuid4().hex[:4]}",
        email=f"{uuid.uuid4().hex[:8]}@test.com",
        owner_id=owner_id,
    )
    db.add(row)
    db.commit()
    db.refresh(row)
    return row


async def _quote(client: AsyncClient, headers: dict, contact_id: int) -> dict:
    response = await client.post(
        "/v1/api/quotes",
        json={
            "contact_id": contact_id,
            "items": [{"description": "Work", "quantity": "1", "unit_price": "100.00", "tax_rate_bp": 0}],
        },
        headers=headers,
    )
    assert response.status_code in (200, 201), response.text
    return response.json()


async def test_quotes_come_back_newest_first(
    client: AsyncClient, auth_headers: dict, test_user, db_session: Session
):
    buyer = _contact(db_session, test_user.tenant_id, test_user.id)
    made = [await _quote(client, auth_headers, buyer.id) for _ in range(3)]

    listed = await client.get("/v1/api/quotes", headers=auth_headers)
    assert listed.status_code == 200, listed.text
    ids = [row["id"] for row in listed.json()]

    assert ids[:3] == [made[-1]["id"], made[-2]["id"], made[0]["id"]], ids


async def test_quotes_written_together_still_have_an_order(
    client: AsyncClient, auth_headers: dict, test_user, db_session: Session
):
    """One transaction gives every row the same created_at, so the id decides."""
    buyer = _contact(db_session, test_user.tenant_id, test_user.id)
    stamp = datetime(2026, 1, 1, tzinfo=timezone.utc)
    made = []
    for _ in range(3):
        quote = await _quote(client, auth_headers, buyer.id)
        db_session.query(Quote).filter(Quote.id == quote["id"]).update({"created_at": stamp})
        made.append(quote["id"])
    db_session.commit()

    listed = await client.get("/v1/api/quotes", headers=auth_headers)
    ids = [row["id"] for row in listed.json()]

    assert ids[:3] == sorted(made, reverse=True), ids


async def test_leads_come_back_newest_first(
    client: AsyncClient, auth_headers: dict, test_user, db_session: Session
):
    stamp = datetime(2026, 1, 1, tzinfo=timezone.utc)
    made = []
    for _ in range(3):
        lead = Lead(
            tenant_id=test_user.tenant_id,
            name=f"Order Lead {uuid.uuid4().hex[:4]}",
            owner_id=test_user.id,
            status="new",
            created_at=stamp,
        )
        db_session.add(lead)
        db_session.commit()
        db_session.refresh(lead)
        made.append(lead.id)

    listed = await client.get("/v1/api/leads/", headers=auth_headers)
    assert listed.status_code == 200, listed.text
    body = listed.json()
    ids = [row["id"] for row in (body["items"] if isinstance(body, dict) else body)]

    assert ids[:3] == sorted(made, reverse=True), ids
