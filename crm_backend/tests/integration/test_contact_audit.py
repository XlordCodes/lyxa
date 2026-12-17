# tests/integration/test_contact_audit.py
"""
The trail covers contacts.

Leads, tasks, invoices and inventory all write an audit row when they change.
Contacts did not, so the one table a sales workspace lives in was the one an
auditor could not read - and a trail with a hole in it is worse than no trail,
because people trust it.

What is pinned: creating, editing and deleting a contact each leave a row that
names the actor, the record and what changed.
"""

import uuid

import pytest
from httpx import AsyncClient
from sqlalchemy.orm import Session

from app.models.audit import AuditLog

pytestmark = pytest.mark.asyncio


def _rows(db: Session, tenant_id: int, contact_id: int):
    db.expire_all()
    return (
        db.query(AuditLog)
        .filter(
            AuditLog.tenant_id == tenant_id,
            AuditLog.entity == "Contact",
            AuditLog.entity_id == contact_id,
        )
        .order_by(AuditLog.id)
        .all()
    )


async def test_creating_a_contact_leaves_an_audit_row(
    client: AsyncClient, auth_headers: dict, test_user, db_session: Session
):
    created = await client.post(
        "/v1/api/contacts",
        json={"name": "Audited Customer", "email": f"a_{uuid.uuid4().hex[:6]}@example.com"},
        headers=auth_headers,
    )
    assert created.status_code in (200, 201), created.text
    contact_id = created.json()["id"]

    rows = _rows(db_session, test_user.tenant_id, contact_id)
    assert rows, "creating a contact left no audit row"
    assert rows[0].action == "create"
    assert rows[0].actor_id == test_user.id
    assert rows[0].changes["name"] == "Audited Customer"


async def test_editing_a_contact_records_what_changed(
    client: AsyncClient, auth_headers: dict, test_user, db_session: Session
):
    created = await client.post(
        "/v1/api/contacts",
        json={"name": "Before", "email": f"b_{uuid.uuid4().hex[:6]}@example.com"},
        headers=auth_headers,
    )
    contact_id = created.json()["id"]

    edited = await client.put(
        f"/v1/api/contacts/{contact_id}", json={"name": "After"}, headers=auth_headers
    )
    assert edited.status_code == 200, edited.text

    updates = [row for row in _rows(db_session, test_user.tenant_id, contact_id) if row.action == "update"]
    assert updates, "editing a contact left no audit row"
    assert updates[0].actor_id == test_user.id
    assert updates[0].changes["name"] == {"before": "Before", "after": "After"}


async def test_deleting_a_contact_keeps_the_record_of_it(
    client: AsyncClient, auth_headers: dict, test_user, db_session: Session
):
    created = await client.post(
        "/v1/api/contacts",
        json={"name": "Gone Soon", "email": f"c_{uuid.uuid4().hex[:6]}@example.com"},
        headers=auth_headers,
    )
    contact_id = created.json()["id"]

    deleted = await client.delete(
        f"/v1/api/contacts/{contact_id}",
        headers={**auth_headers, "X-Confirm-Password": "SecurePass123!"},
    )
    assert deleted.status_code in (200, 204), deleted.text

    rows = _rows(db_session, test_user.tenant_id, contact_id)
    actions = [row.action for row in rows]
    assert "delete" in actions, f"deleting a contact left no audit row: {actions}"
    assert rows[-1].changes["name"] == "Gone Soon"
