# tests/integration/test_issue_draft.py
"""
Issuing a draft that is already in the register.

A draft has no serial and no tax document, so it cannot take a payment and
nothing can be chased against it: a draft the workspace cannot issue is a
document that exists only to be abandoned. The other half of the draft route is
this one, and it has to behave exactly like issuing a new invoice:

- the serial comes from the same writer, so a draft and a new invoice never
  share a number;
- a refused issue burns no number and leaves the draft a draft;
- the same identity guard applies, so a workspace without its own tax identity
  cannot issue a draft either;
- the description, quantity and price stay the draft's own - they are what the
  customer agreed to - and only the Rule 46 details come from the request;
- a draft belonging to another workspace is a 404, not a 400.
"""

from datetime import datetime, timezone
from decimal import Decimal

import pytest
from httpx import AsyncClient
from sqlalchemy.orm import Session

from app.models.crm import Contact
from app.models.finance import Invoice, InvoiceItem, LedgerEntry
from app.services import invoice_issue

pytestmark = pytest.mark.asyncio

MOMENT = datetime(2026, 12, 13, 10, 0, tzinfo=timezone.utc)


def _workspace(db: Session, user, **overrides):
    from app.models.tenant import Tenant

    tenant = db.query(Tenant).filter(Tenant.id == user.tenant_id).one()
    fields = dict(
        legal_name="Northstar Trading",
        gstin="33AABCN1234M1Z5",
        state_code="33",
        address_line1="12 Mount Road",
        city="Chennai",
        currency="INR",
    )
    fields.update(overrides)
    for key, value in fields.items():
        setattr(tenant, key, value)
    db.commit()
    db.refresh(tenant)
    return tenant


def _draft(db: Session, user, *, price="500.00", quantity=2, state="29"):
    """A draft as the draft form writes one: no serial, no HSN, no tax."""
    contact = Contact(
        tenant_id=user.tenant_id,
        name="Ananya Rao",
        owner_id=user.id,
        gstin="29AAGCR5678N1Z2",
        billing_state_code=state,
        billing_address="4 Residency Road, Bengaluru",
    )
    db.add(contact)
    db.commit()
    db.refresh(contact)

    invoice = Invoice(
        tenant_id=user.tenant_id,
        contact_id=contact.id,
        total_amount=Decimal(price) * quantity,
        status="draft",
    )
    db.add(invoice)
    db.commit()
    db.refresh(invoice)
    db.add(
        InvoiceItem(
            invoice_id=invoice.id,
            tenant_id=user.tenant_id,
            description="Consulting engagement",
            quantity=quantity,
            unit_price=Decimal(price),
        )
    )
    db.commit()
    db.refresh(invoice)
    return invoice


def _body(invoice: Invoice, rate=1800, hsn="998311", unit="HRS"):
    return {
        "items": [
            {"item_id": item.id, "hsn_sac": hsn, "unit": unit, "tax_rate_bp": rate}
            for item in invoice.items
        ]
    }


async def test_issuing_a_draft_assigns_a_serial_and_keeps_what_was_agreed(
    client: AsyncClient, auth_headers: dict, test_user, db_session: Session
):
    _workspace(db_session, test_user)
    invoice = _draft(db_session, test_user)

    response = await client.post(
        f"/v1/api/finance/invoices/{invoice.id}/issue",
        json=_body(invoice),
        headers=auth_headers,
    )

    assert response.status_code == 200, response.text
    body = response.json()
    assert body["status"] == "issued"
    assert body["invoice_number"].startswith("INV/2026-27/")

    db_session.expire_all()
    issued = db_session.get(Invoice, invoice.id)
    # Inter-state (Tamil Nadu issues to Karnataka): 18% of 1000 is 180.
    assert issued.subtotal == Decimal("1000.00")
    assert issued.tax_total == Decimal("180.00")
    assert issued.total_amount == Decimal("1180.00")
    assert issued.place_of_supply_state_code == "29"
    assert issued.tax_treatment == "inter_state"
    assert issued.issuer_gstin == "33AABCN1234M1Z5"

    # The line keeps what the customer agreed to, and gains the tax detail.
    line = db_session.query(InvoiceItem).filter(InvoiceItem.invoice_id == invoice.id).one()
    assert line.description == "Consulting engagement"
    assert line.quantity == 2
    assert line.unit_price == Decimal("500.00")
    assert line.hsn_sac == "998311"
    assert line.unit == "HRS"
    assert line.tax_rate_bp == 1800
    assert line.igst_amount == Decimal("180.00")

    # Issuing is money owed, revenue earned and tax owed, like any other issue.
    entries = (
        db_session.query(LedgerEntry)
        .filter(LedgerEntry.reference_id == invoice.id, LedgerEntry.reference_entity == "Invoice")
        .all()
    )
    assert {entry.account for entry in entries} == {"receivable", "revenue", "tax_payable"}


async def test_issuing_the_same_draft_twice_is_refused_and_takes_no_serial(
    client: AsyncClient, auth_headers: dict, test_user, db_session: Session
):
    _workspace(db_session, test_user)
    invoice = _draft(db_session, test_user)

    first = await client.post(
        f"/v1/api/finance/invoices/{invoice.id}/issue", json=_body(invoice), headers=auth_headers
    )
    assert first.status_code == 200, first.text

    db_session.expire_all()
    from app.models.tenant import Tenant

    tenant = db_session.get(Tenant, test_user.tenant_id)
    db_session.refresh(tenant)
    serial_after_first = db_session.get(Invoice, invoice.id).invoice_number
    counter_after_first = tenant.next_invoice_serial

    second = await client.post(
        f"/v1/api/finance/invoices/{invoice.id}/issue", json=_body(invoice), headers=auth_headers
    )

    assert second.status_code == 400, second.text
    assert "already" in second.text.lower()

    db_session.expire_all()
    db_session.refresh(tenant)
    assert db_session.get(Invoice, invoice.id).invoice_number == serial_after_first
    # The refusal took nothing from the counter either.
    assert tenant.next_invoice_serial == counter_after_first


async def test_a_workspace_without_a_tax_identity_cannot_issue_a_draft(
    client: AsyncClient, auth_headers: dict, test_user, db_session: Session
):
    _workspace(db_session, test_user, gstin=None)
    invoice = _draft(db_session, test_user)

    response = await client.post(
        f"/v1/api/finance/invoices/{invoice.id}/issue", json=_body(invoice), headers=auth_headers
    )

    assert response.status_code == 400, response.text
    assert "gstin" in response.text.lower()

    db_session.expire_all()
    assert db_session.get(Invoice, invoice.id).status == "draft"
    assert db_session.get(Invoice, invoice.id).invoice_number is None


async def test_a_line_without_its_tax_detail_is_named_rather_than_guessed(
    client: AsyncClient, auth_headers: dict, test_user, db_session: Session
):
    _workspace(db_session, test_user)
    invoice = _draft(db_session, test_user)

    response = await client.post(
        f"/v1/api/finance/invoices/{invoice.id}/issue",
        json={"items": []},
        headers=auth_headers,
    )

    # An empty list is refused by the request model before it reaches the
    # service: there is nothing to issue from.
    assert response.status_code == 422, response.text

    # A body that names a line id the draft does not have is the service's
    # refusal, and it says which line is short of its details.
    response = await client.post(
        f"/v1/api/finance/invoices/{invoice.id}/issue",
        json={"items": [{"item_id": 10_000_000, "hsn_sac": "998311", "unit": "HRS", "tax_rate_bp": 1800}]},
        headers=auth_headers,
    )
    assert response.status_code == 400, response.text
    assert "Consulting engagement" in response.text

    db_session.expire_all()
    assert db_session.get(Invoice, invoice.id).status == "draft"


async def test_another_workspaces_draft_is_not_found(
    client: AsyncClient, auth_headers: dict, test_user, db_session: Session
):
    from app.models.tenant import Tenant
    from app.models.auth import User

    _workspace(db_session, test_user)
    other = Tenant(name="Other Workspace")
    db_session.add(other)
    db_session.commit()
    db_session.refresh(other)
    other_user = User(
        email=f"other_{other.id}@example.com",
        hashed_password="x",
        name="Other Owner",
        tenant_id=other.id,
    )
    db_session.add(other_user)
    db_session.commit()
    db_session.refresh(other_user)

    invoice = _draft(db_session, other_user)

    response = await client.post(
        f"/v1/api/finance/invoices/{invoice.id}/issue", json=_body(invoice), headers=auth_headers
    )

    assert response.status_code == 404, response.text
    db_session.expire_all()
    assert db_session.get(Invoice, invoice.id).status == "draft"


async def test_a_draft_carried_no_receivable_and_issuing_writes_it_once(
    client: AsyncClient, auth_headers: dict, test_user, db_session: Session
):
    """
    The draft form used to debit receivables for a form nobody had issued, and
    issuing then debited the same money again. One issue, one receivable.
    """
    _workspace(db_session, test_user)
    invoice = _draft(db_session, test_user)

    # A draft written by the old code: a debit against a document with no serial.
    db_session.add(
        LedgerEntry(
            tenant_id=test_user.tenant_id,
            transaction_type="debit",
            amount=Decimal("1000.00"),
            description=f"Invoice #{invoice.id} Generated",
            reference_entity="Invoice",
            reference_id=invoice.id,
        )
    )
    db_session.commit()

    response = await client.post(
        f"/v1/api/finance/invoices/{invoice.id}/issue", json=_body(invoice), headers=auth_headers
    )
    assert response.status_code == 200, response.text

    db_session.expire_all()
    entries = (
        db_session.query(LedgerEntry)
        .filter(LedgerEntry.reference_id == invoice.id, LedgerEntry.reference_entity == "Invoice")
        .all()
    )
    debits = sum(
        (entry.amount for entry in entries if entry.transaction_type == "debit"), start=Decimal("0")
    )
    assert debits == Decimal("1180.00"), "the old draft debit was counted on top of the issue"
    assert len(entries) == 3, f"expected the three issue entries, found {len(entries)}"
