# tests/integration/test_print_keeps_the_issued_supplier.py
"""
A printed tax invoice keeps saying what it said when it was issued.

The browser print view took the supplier block from the live workspace identity,
while the PDF emailed to the customer took it from the copy stored on the
invoice. So correcting the workspace address rewrote a document already in a
customer's hands: the same invoice printed one address before the change and
another after it, and nothing was ever re-issued.

What the print view reads is this response, so this is where the guarantee
lives: the invoice carries its own supplier, and that copy does not move when
the workspace identity does.
"""

from decimal import Decimal

import pytest
from httpx import AsyncClient
from sqlalchemy.orm import Session

from app.models.crm import Contact

pytestmark = pytest.mark.asyncio

IDENTITY = {
    "legal_name": "Northstar Trading",
    "gstin": "33AABCN1234M1ZO",
    "state_code": "33",
    "address_line1": "12 Mount Road",
    "city": "Chennai",
    "postal_code": "600002",
}

MOVED = {
    "legal_name": "Northstar Trading Private Limited",
    "address_line1": "88 Sayyaji Rao Road",
    "city": "Mysuru",
    "postal_code": "570001",
}

SUPPLIER_FIELDS = ("issuer_name", "issuer_gstin", "issuer_state_code", "issuer_address")


async def _issue_one(client: AsyncClient, headers: dict, db: Session, tenant_id: int, owner_id: int) -> int:
    contact = Contact(
        tenant_id=tenant_id,
        name="Ananya Rao",
        owner_id=owner_id,
        billing_state_code="29",
        billing_address="4 Residency Road, Bengaluru",
    )
    db.add(contact)
    db.commit()
    db.refresh(contact)

    response = await client.post(
        "/v1/api/finance/invoices/issue",
        json={
            "contact_id": contact.id,
            "items": [
                {
                    "description": "Consulting engagement",
                    "quantity": 1,
                    "unit_price": "1000.00",
                    "hsn_sac": "998311",
                    "unit": "HRS",
                    "tax_rate_bp": 1800,
                }
            ],
        },
        headers=headers,
    )
    assert response.status_code == 201, response.text
    return response.json()["id"]


async def test_the_printed_supplier_does_not_move_when_the_workspace_does(
    client: AsyncClient, db_session: Session, make_workspace_user, headers_for
):
    me = make_workspace_user()
    headers = headers_for(me)

    saved = await client.patch(
        f"/v1/api/tenants/{me.tenant_id}", json={**IDENTITY, "currency": "INR"}, headers=headers
    )
    assert saved.status_code == 200, saved.text

    invoice_id = await _issue_one(client, headers, db_session, me.tenant_id, me.id)

    first = await client.get(f"/v1/api/finance/invoices/{invoice_id}", headers=headers)
    assert first.status_code == 200, first.text
    printed_before = {field: first.json().get(field) for field in SUPPLIER_FIELDS}
    assert printed_before["issuer_name"] == "Northstar Trading"
    assert printed_before["issuer_gstin"] == "33AABCN1234M1ZO"
    assert "12 Mount Road" in printed_before["issuer_address"]
    assert "Chennai" in printed_before["issuer_address"]

    moved = await client.patch(f"/v1/api/tenants/{me.tenant_id}", json=MOVED, headers=headers)
    assert moved.status_code == 200, moved.text

    # The live identity really did change, so the assertion below is about the
    # invoice keeping its own copy rather than about the change not happening.
    live = await client.get("/v1/api/finance/gst/supplier", headers=headers)
    assert live.status_code == 200, live.text
    assert live.json()["legal_name"] == "Northstar Trading Private Limited"
    assert live.json()["city"] == "Mysuru"

    second = await client.get(f"/v1/api/finance/invoices/{invoice_id}", headers=headers)
    assert second.status_code == 200, second.text
    printed_after = {field: second.json().get(field) for field in SUPPLIER_FIELDS}

    assert printed_after == printed_before, (
        "the print view reads this response: changing the workspace rewrote an "
        f"invoice already in a customer's hands\nbefore: {printed_before}\nafter:  {printed_after}"
    )


async def test_an_invoice_with_no_snapshot_reports_none_so_the_print_view_can_fall_back(
    client: AsyncClient, db_session: Session, make_workspace_user, headers_for
):
    """
    An imported invoice, or one issued before snapshots existed, has nothing to
    print from its own row. Those fields are null rather than filled in from the
    live workspace, which is what tells the print view to fall back.
    """
    me = make_workspace_user()
    headers = headers_for(me)

    contact = Contact(
        tenant_id=me.tenant_id,
        name="Imported Customer",
        owner_id=me.id,
        billing_state_code="29",
    )
    db_session.add(contact)
    db_session.commit()
    db_session.refresh(contact)

    created = await client.post(
        "/v1/api/finance/invoices",
        json={"contact_id": contact.id, "items": [{"description": "Imported work", "quantity": 1, "unit_price": "500.00"}]},
        headers=headers,
    )
    assert created.status_code == 201, created.text

    read = await client.get(f"/v1/api/finance/invoices/{created.json()['id']}", headers=headers)
    assert read.status_code == 200, read.text
    body = read.json()
    assert body["issuer_name"] is None
    assert body["issuer_address"] is None
    assert Decimal(str(body["total_amount"])) == Decimal("500.00")
