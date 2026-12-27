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
from tests.stages import stage_id_for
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


@pytest.mark.asyncio
async def test_search_matches_the_record_and_the_total_follows(
    client: AsyncClient, db_session, make_workspace_user, headers_for
):
    """`q` filters server-side, and X-Total-Count counts what the search found.

    The palette relies on both: it asks for five rows per kind, and it has to be
    able to say "no matches" instead of "nothing here".
    """
    me = make_workspace_user()
    other = make_workspace_user(name="Someone Else")

    sara = Contact(tenant_id=me.tenant_id, owner_id=me.id, name="Sara Dsouza",
                   email="sara@buyer.example", phone="+919831000001",
                   custom_fields={"company": "Harper Textiles"})
    ravi = Contact(tenant_id=me.tenant_id, owner_id=me.id, name="Ravi Kumar",
                   email="ravi@buyer.example", phone="+919831000002",
                   custom_fields={"company": "Kumar Exports"})
    db_session.add_all([sara, ravi])
    db_session.add(Contact(tenant_id=other.tenant_id, owner_id=other.id, name="Sara Elsewhere",
                           email="sara@other.example"))
    db_session.commit()

    # by name
    res = await client.get("/v1/api/contacts?q=sara", headers=headers_for(me))
    assert res.status_code == 200, res.text
    assert [c["name"] for c in res.json()] == ["Sara Dsouza"], res.text
    assert res.headers.get("x-total-count") == "1", res.headers

    # by company, which lives in custom_fields
    res = await client.get("/v1/api/contacts?q=harper", headers=headers_for(me))
    assert [c["name"] for c in res.json()] == ["Sara Dsouza"], res.text

    # by phone fragment
    res = await client.get("/v1/api/contacts?q=9831000002", headers=headers_for(me))
    assert [c["name"] for c in res.json()] == ["Ravi Kumar"], res.text

    # no matches is an empty page with a zero total, not an error
    res = await client.get("/v1/api/contacts?q=nobody-by-that-name", headers=headers_for(me))
    assert res.status_code == 200
    assert res.json() == []
    assert res.headers.get("x-total-count") == "0", res.headers

    # another workspace's Sara is never returned
    res = await client.get("/v1/api/contacts?q=sara", headers=headers_for(me))
    assert all(c["name"] != "Sara Elsewhere" for c in res.json())


@pytest.mark.asyncio
async def test_lead_and_deal_search(
    client: AsyncClient, db_session, make_workspace_user, headers_for
):
    me = make_workspace_user()
    maya = Lead(tenant_id=me.tenant_id, name="Maya Textiles", email="maya@buyer.example",
                phone="+919831000011", owner_id=me.id, status="new")
    gopal = Lead(tenant_id=me.tenant_id, name="Gopal Textiles", email="gopal@buyer.example",
                 phone="+919831000012", owner_id=me.id, status="new")
    db_session.add_all([maya, gopal])
    db_session.commit()
    db_session.add_all([
        Deal(tenant_id=me.tenant_id, lead_id=maya.id, value_cents=5000,
             stage_id=stage_id_for(db_session, me.tenant_id, "new"), seller_id=me.id),
        Deal(tenant_id=me.tenant_id, lead_id=gopal.id, value_cents=7000,
             stage_id=stage_id_for(db_session, me.tenant_id, "new"), seller_id=me.id),
    ])
    db_session.commit()

    res = await client.get("/v1/api/leads/?q=maya", headers=headers_for(me))
    assert [l["name"] for l in res.json()] == ["Maya Textiles"], res.text
    assert res.headers.get("x-total-count") == "1"

    res = await client.get("/v1/api/leads/?q=textiles", headers=headers_for(me))
    assert len(res.json()) == 2, res.text

    # a deal is found by the lead it belongs to
    res = await client.get("/v1/api/deals/?q=maya", headers=headers_for(me))
    assert len(res.json()) == 1, res.text
    assert res.headers.get("x-total-count") == "1"

    res = await client.get("/v1/api/deals/?q=nobody", headers=headers_for(me))
    assert res.json() == []
    assert res.headers.get("x-total-count") == "0"
