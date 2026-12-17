# tests/integration/test_an_audit_row_survives_its_request.py
"""
An audit row and the change it describes are one unit.

The request session is closed without a commit, so anything written after the
last commit is rolled back. A repo that commits inside itself makes every audit
row written after it decorative: five successful deal writes left zero rows in
the trail while the changes themselves persisted, and the export guard's record
had never been written at all.

The rule these pin: the service owns the transaction, and it commits after the
audit row. Where no service owns it - the export route - the writer commits.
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
        name=f"Audit Buyer {uuid.uuid4().hex[:4]}",
        owner_id=owner_id,
        status="new",
    )
    db.add(lead)
    db.commit()
    db.refresh(lead)
    return lead


async def _deal(client: AsyncClient, headers: dict, lead_id: int) -> dict:
    response = await client.post(
        "/v1/api/deals/",
        json={"lead_id": lead_id, "value_cents": 1000, "stage": "new"},
        headers=headers,
    )
    assert response.status_code in (200, 201), response.text
    return response.json()


def _rows(db: Session, deal_id: int) -> list[AuditLog]:
    db.expire_all()
    return (
        db.query(AuditLog)
        .filter(AuditLog.entity == "Deal", AuditLog.entity_id == deal_id)
        .order_by(AuditLog.id)
        .all()
    )


async def test_a_deal_update_leaves_a_row_behind(
    client: AsyncClient, auth_headers: dict, test_user, db_session: Session
):
    lead = _lead(db_session, test_user.tenant_id, test_user.id)
    deal = await _deal(client, auth_headers, lead.id)

    changed = await client.patch(
        f"/v1/api/deals/{deal['id']}", json={"value_cents": 424242}, headers=auth_headers
    )
    assert changed.status_code == 200, changed.text

    rows = _rows(db_session, deal["id"])
    actions = [row.action for row in rows]
    assert "update" in actions, f"the change left no row: {actions}"
    update = next(row for row in rows if row.action == "update")
    assert update.changes["value_cents"] == {"old": 1000, "new": 424242}


async def test_a_reopen_leaves_a_row_behind(
    client: AsyncClient, auth_headers: dict, test_user, db_session: Session
):
    lead = _lead(db_session, test_user.tenant_id, test_user.id)
    deal = await _deal(client, auth_headers, lead.id)
    await client.patch(f"/v1/api/deals/{deal['id']}", json={"stage": "won"}, headers=auth_headers)

    reopened = await client.post(
        f"/v1/api/deals/{deal['id']}/reopen", json={"stage": "negotiation"}, headers=auth_headers
    )
    assert reopened.status_code == 200, reopened.text

    actions = [row.action for row in _rows(db_session, deal["id"])]
    assert "reopen" in actions, f"the reopen left no row: {actions}"


async def test_an_export_is_written_down(
    client: AsyncClient, auth_headers: dict, test_user, db_session: Session
):
    started = await client.post(
        "/v1/api/exports/jobs", json={"kind": "contacts", "filters": {}}, headers=auth_headers
    )
    assert started.status_code == 201, started.text

    db_session.expire_all()
    rows = (
        db_session.query(AuditLog)
        .filter(AuditLog.entity == "Export", AuditLog.tenant_id == test_user.tenant_id)
        .all()
    )
    assert rows, "the export was never written down"
    assert rows[0].meta["dataset"] == "contacts"
