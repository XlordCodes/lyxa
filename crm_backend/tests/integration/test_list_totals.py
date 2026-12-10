# tests/integration/test_list_totals.py
"""
Every list endpoint reports how many rows match, not just the page it returned.

Without this a client asking for 500 rows cannot tell 500 from 501: the app
renders the first page as if it were the whole list. The total travels in the
X-Total-Count header, and it has to count with the same filters as the page, or
paging past the end silently shows nothing while claiming more rows exist.
"""

import uuid

import pytest
from httpx import AsyncClient

from app.models.bulk import BulkJob
from app.models.crm import Contact, Deal, Lead
from app.models.finance import Invoice
from app.models.inventory import Product


def _contact(db, tenant_id: int, owner_id: int, name: str) -> Contact:
    row = Contact(
        tenant_id=tenant_id,
        owner_id=owner_id,
        name=name,
        email=f"{uuid.uuid4().hex[:8]}@example.com",
    )
    db.add(row)
    db.commit()
    return row


def _lead(db, tenant_id: int, owner_id: int, status: str = "new") -> Lead:
    row = Lead(tenant_id=tenant_id, name=f"Lead {uuid.uuid4().hex[:6]}", owner_id=owner_id, status=status)
    db.add(row)
    db.commit()
    return row


@pytest.mark.asyncio
async def test_every_list_reports_a_total_that_ignores_the_page(
    client: AsyncClient, db_session, make_workspace_user, headers_for
):
    me = make_workspace_user()
    other = make_workspace_user(name="Someone Else")

    for i in range(3):
        _contact(db_session, me.tenant_id, me.id, f"Contact {i}")
    _contact(db_session, other.tenant_id, other.id, "Foreign contact")

    leads = [_lead(db_session, me.tenant_id, me.id) for _ in range(2)]
    _lead(db_session, other.tenant_id, other.id)

    for lead in leads:
        db_session.add(Deal(tenant_id=me.tenant_id, lead_id=lead.id, value_cents=1000, seller_id=me.id))
    db_session.commit()

    contact = db_session.query(Contact).filter(Contact.tenant_id == me.tenant_id).first()
    db_session.add(Invoice(tenant_id=me.tenant_id, contact_id=contact.id, total_amount=100, currency="USD"))
    db_session.add(Product(tenant_id=me.tenant_id, sku=f"SKU-{uuid.uuid4().hex[:6]}", name="Roll", price=10))
    db_session.add(BulkJob(tenant_id=me.tenant_id, template_name="invoice_ready", channel="whatsapp"))
    db_session.commit()

    expected = {
        "/v1/api/contacts": 3,
        "/v1/api/leads/": 2,
        "/v1/api/deals/": 2,
        "/v1/api/finance/invoices": 1,
        "/v1/api/inventory/products": 1,
        "/v1/api/bulk/jobs": 1,
    }

    for path, total in expected.items():
        res = await client.get(f"{path}?skip=0&limit=1", headers=headers_for(me))
        assert res.status_code == 200, (path, res.text)
        assert len(res.json()) == 1, (path, "page should be one row")
        assert res.headers.get("x-total-count") == str(total), (path, res.headers)

    # A second workspace sees its own totals, never the first workspace's rows.
    res = await client.get("/v1/api/contacts?skip=0&limit=1", headers=headers_for(other))
    assert res.headers.get("x-total-count") == "1", res.headers


@pytest.mark.asyncio
async def test_lead_total_follows_the_status_filter(
    client: AsyncClient, db_session, make_workspace_user, headers_for
):
    me = make_workspace_user()
    _lead(db_session, me.tenant_id, me.id, status="new")
    _lead(db_session, me.tenant_id, me.id, status="new")
    _lead(db_session, me.tenant_id, me.id, status="contacted")

    res = await client.get("/v1/api/leads/?statuses=new", headers=headers_for(me))
    assert res.status_code == 200, res.text
    assert res.headers.get("x-total-count") == "2", res.headers

    res = await client.get("/v1/api/leads/", headers=headers_for(me))
    assert res.headers.get("x-total-count") == "3", res.headers
