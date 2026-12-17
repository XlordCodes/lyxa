# tests/integration/test_a_closed_deal_is_finished.py
"""
A won or lost deal does not change, and every deal write is in the trail.

A won deal accepted a value change to 99,999.99 and a move back into the
negotiation column, and a lost deal accepted a flip to won at 1.00 - all 200, all
silent. Closing a deal ends it: reopening is its own action, audited as one.

The audit log had no Deal entity at all. A deal's history lived only on the lead
that produced it, so a deal created by hand had none, and a conversion recorded
the lead but not the deal it made.
"""

import uuid

import pytest
from httpx import AsyncClient
from sqlalchemy.orm import Session

from app.models.audit import AuditLog
from app.models.crm import Lead

pytestmark = pytest.mark.asyncio


def _lead(db: Session, tenant_id: int, owner_id: int) -> Lead:
    lead = Lead(
        tenant_id=tenant_id,
        name=f"Deal Buyer {uuid.uuid4().hex[:4]}",
        owner_id=owner_id,
        status="new",
    )
    db.add(lead)
    db.commit()
    db.refresh(lead)
    return lead


async def _deal(client: AsyncClient, headers: dict, lead_id: int, value_cents: int = 10000) -> dict:
    """A deal opened in the pipeline, then closed, which is how one gets closed."""
    response = await client.post(
        "/v1/api/deals/",
        json={"lead_id": lead_id, "value_cents": value_cents, "stage": "new"},
        headers=headers,
    )
    assert response.status_code in (200, 201), response.text
    return response.json()


async def _close(client: AsyncClient, headers: dict, deal_id: int, stage: str = "won") -> dict:
    response = await client.patch(
        f"/v1/api/deals/{deal_id}", json={"stage": stage}, headers=headers
    )
    assert response.status_code == 200, response.text
    return response.json()


def _read(client: AsyncClient, headers: dict, deal_id: int):
    """There is no single-deal GET: the list is filtered by lead."""
    return client.get("/v1/api/deals/", params={"lead_id": None}, headers=headers)


async def test_a_won_deal_does_not_take_a_new_value(
    client: AsyncClient, auth_headers: dict, test_user, db_session: Session
):
    lead = _lead(db_session, test_user.tenant_id, test_user.id)
    deal = await _deal(client, auth_headers, lead.id)
    closed = await _close(client, auth_headers, deal["id"])

    refused = await client.patch(
        f"/v1/api/deals/{deal['id']}", json={"value_cents": 9999999}, headers=auth_headers
    )

    assert refused.status_code == 409, refused.text
    assert "no longer changes" in refused.json()["error"]["message"]
    from app.models.crm import Deal

    db_session.expire_all()
    assert db_session.get(Deal, deal["id"]).value_cents == closed["value_cents"]


async def test_a_won_deal_cannot_walk_back_a_stage(
    client: AsyncClient, auth_headers: dict, test_user, db_session: Session
):
    lead = _lead(db_session, test_user.tenant_id, test_user.id)
    deal = await _deal(client, auth_headers, lead.id)
    await _close(client, auth_headers, deal["id"])

    refused = await client.patch(
        f"/v1/api/deals/{deal['id']}", json={"stage": "negotiation"}, headers=auth_headers
    )

    assert refused.status_code == 409, refused.text
    from app.models.crm import Deal

    db_session.expire_all()
    assert db_session.get(Deal, deal["id"]).stage == "won"


async def test_a_lost_deal_cannot_be_flipped_to_won(
    client: AsyncClient, auth_headers: dict, test_user, db_session: Session
):
    lead = _lead(db_session, test_user.tenant_id, test_user.id)
    deal = await _deal(client, auth_headers, lead.id, value_cents=5000)
    await _close(client, auth_headers, deal["id"], stage="lost")

    refused = await client.patch(
        f"/v1/api/deals/{deal['id']}", json={"stage": "won", "value_cents": 100}, headers=auth_headers
    )

    assert refused.status_code == 409, refused.text


async def test_reopening_is_its_own_audited_action(
    client: AsyncClient, auth_headers: dict, test_user, db_session: Session
):
    lead = _lead(db_session, test_user.tenant_id, test_user.id)
    deal = await _deal(client, auth_headers, lead.id)
    await _close(client, auth_headers, deal["id"])

    reopened = await client.post(
        f"/v1/api/deals/{deal['id']}/reopen", json={"stage": "negotiation"}, headers=auth_headers
    )
    assert reopened.status_code == 200, reopened.text
    assert reopened.json()["stage"] == "negotiation"

    db_session.expire_all()
    rows = (
        db_session.query(AuditLog)
        .filter(AuditLog.entity == "Deal", AuditLog.entity_id == deal["id"])
        .order_by(AuditLog.id)
        .all()
    )
    actions = [row.action for row in rows]
    assert "create" in actions, actions
    assert "reopen" in actions, actions
    reopen_row = next(row for row in rows if row.action == "reopen")
    assert reopen_row.changes["stage"] == {"old": "won", "new": "negotiation"}

    # And it is open again, so it can be edited.
    edited = await client.patch(
        f"/v1/api/deals/{deal['id']}", json={"value_cents": 20000}, headers=auth_headers
    )
    assert edited.status_code == 200, edited.text
    assert edited.json()["value_cents"] == 20000


async def test_reopening_an_open_deal_is_refused(
    client: AsyncClient, auth_headers: dict, test_user, db_session: Session
):
    lead = _lead(db_session, test_user.tenant_id, test_user.id)
    deal = await _deal(client, auth_headers, lead.id, value_cents=1000)

    refused = await client.post(
        f"/v1/api/deals/{deal['id']}/reopen", json={"stage": "negotiation"}, headers=auth_headers
    )

    assert refused.status_code == 409, refused.text
    assert "already open" in refused.json()["error"]["message"]


async def test_a_conversion_writes_the_lead_and_the_deal(
    client: AsyncClient, auth_headers: dict, test_user, db_session: Session
):
    lead = _lead(db_session, test_user.tenant_id, test_user.id)

    converted = await client.post(
        f"/v1/api/leads/{lead.id}/convert?value_cents=50000", headers=auth_headers
    )
    assert converted.status_code == 200, converted.text
    deal_id = converted.json()["id"]

    db_session.expire_all()
    lead_rows = (
        db_session.query(AuditLog)
        .filter(AuditLog.entity == "Lead", AuditLog.entity_id == lead.id, AuditLog.action == "convert")
        .all()
    )
    deal_rows = (
        db_session.query(AuditLog)
        .filter(AuditLog.entity == "Deal", AuditLog.entity_id == deal_id)
        .all()
    )

    assert lead_rows, "the conversion is no longer recorded on the lead"
    assert deal_rows, "the deal the conversion produced has no audit row of its own"
    assert deal_rows[0].action == "create"
    assert deal_rows[0].changes["lead_id"]["new"] == lead.id
    assert deal_rows[0].changes["value_cents"]["new"] == 50000
