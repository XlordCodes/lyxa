# tests/integration/test_a_credit_note_takes_money_off.py
"""
A credit note takes money off an invoice, and every reader agrees it did.

The product had two ways to change what a customer owes and neither is this one:
void the whole invoice, which erases the charge, or record a payment, which
reduces the balance by saying money arrived. Neither can say "400 less, because
the customer returned one of them".

The class of bug this guards against is the one the part-paid invoice taught: a
writer writes a fact and a reader does not read it. So a credit note is checked
against every place that answers "what is still owed" - the invoice's own balance,
the receivables board, the sales summary - not only the one that was easiest to
reach.
"""

from datetime import datetime, timedelta, timezone
from decimal import Decimal

import pytest

from app.models.crm import Contact
from app.models.finance import Invoice

pytestmark = pytest.mark.asyncio


def _workspace(db, user, currency="INR"):
    from app.models.tenant import Tenant

    tenant = db.query(Tenant).filter(Tenant.id == user.tenant_id).one()
    tenant.legal_name = "Lyxa Trading"
    tenant.gstin = "33AABCN1234M1ZO"
    tenant.state_code = "33"
    tenant.address_line1 = "12 Mount Road"
    tenant.city = "Chennai"
    tenant.postal_code = "600002"
    tenant.currency = currency
    db.commit()
    return tenant


def _contact(db, user) -> Contact:
    contact = Contact(
        tenant_id=user.tenant_id,
        name="Ananya Rao",
        email="ananya@example.in",
        owner_id=user.id,
        billing_state_code="29",
        billing_address="4 Residency Road, Bengaluru",
    )
    db.add(contact)
    db.commit()
    db.refresh(contact)
    return contact


async def _issued_invoice(client, headers, contact_id, amount, due_days=10):
    issued = await client.post(
        "/v1/api/finance/invoices/issue",
        json={
            "contact_id": contact_id,
            "due_date": (datetime.now(timezone.utc) + timedelta(days=due_days)).isoformat(),
            "items": [
                {
                    "description": "Consulting",
                    "quantity": "1",
                    "unit_price": amount,
                    "hsn_sac": "998311",
                    "unit": "HRS",
                    "tax_rate_bp": 0,
                }
            ],
        },
        headers=headers,
    )
    assert issued.status_code == 201, issued.text
    return issued.json()


async def test_a_credit_note_takes_exactly_its_amount_off_the_invoice(
    client, db_session, make_workspace_user, headers_for
):
    me = make_workspace_user()
    _workspace(db_session, me)
    contact = _contact(db_session, me)
    headers = headers_for(me)

    invoice = await _issued_invoice(client, headers, contact.id, "3360.00")
    assert Decimal(str(invoice["balance"])) == Decimal("3360.00")

    credited = await client.post(
        f"/v1/api/finance/invoices/{invoice['id']}/credit-notes",
        json={"amount": "400.00", "reason": "One unit returned"},
        headers=headers,
    )
    assert credited.status_code == 200, credited.text
    body = credited.json()

    # The invoice is a document the customer holds: its total does not move.
    assert Decimal(str(body["total_amount"])) == Decimal("3360.00")
    assert Decimal(str(body["amount_credited"])) == Decimal("400.00")
    assert Decimal(str(body["balance"])) == Decimal("2960.00")
    assert len(body["credit_notes"]) == 1
    note = body["credit_notes"][0]
    assert note["number"] == f"CN-{invoice['invoice_number']}/1"
    assert note["reason"] == "One unit returned"
    assert Decimal(str(note["amount"])) == Decimal("400.00")

    # And the row is real, not only the response.
    db_session.expire_all()
    stored = db_session.query(Invoice).filter(Invoice.id == invoice["id"]).one()
    assert len(stored.credit_notes) == 1
    assert stored.total_amount == Decimal("3360.00")


async def test_every_reader_counts_the_credit(
    client, db_session, make_workspace_user, headers_for
):
    """The board and the dashboard answer the same question as the invoice."""
    me = make_workspace_user()
    _workspace(db_session, me)
    contact = _contact(db_session, me)
    headers = headers_for(me)

    invoice = await _issued_invoice(client, headers, contact.id, "3360.00", due_days=-5)
    credited = await client.post(
        f"/v1/api/finance/invoices/{invoice['id']}/credit-notes",
        json={"amount": "400.00", "reason": "Goodwill"},
        headers=headers,
    )
    assert credited.status_code == 200, credited.text

    board = await client.get("/v1/api/finance/receivables", headers=headers)
    assert board.status_code == 200, board.text
    # The board groups by customer and currency, so one customer with one
    # invoice is one row, and the row is the balance.
    rows = board.json().get("rows") or board.json().get("invoices") or []
    assert len(rows) == 1, board.json()
    assert Decimal(str(rows[0].get("outstanding"))) == Decimal("2960.00"), board.json()

    summary = (await client.get("/v1/api/analytics/sales-summary", headers=headers)).json()
    assert summary["receivables"]["total_cents"] == 296000, summary["receivables"]


async def test_a_credit_larger_than_what_is_left_is_refused(
    client, db_session, make_workspace_user, headers_for
):
    me = make_workspace_user()
    _workspace(db_session, me)
    contact = _contact(db_session, me)
    headers = headers_for(me)

    invoice = await _issued_invoice(client, headers, contact.id, "1000.00")
    first = await client.post(
        f"/v1/api/finance/invoices/{invoice['id']}/credit-notes",
        json={"amount": "600.00", "reason": "Returned"},
        headers=headers,
    )
    assert first.status_code == 200, first.text

    too_much = await client.post(
        f"/v1/api/finance/invoices/{invoice['id']}/credit-notes",
        json={"amount": "500.00", "reason": "Returned"},
        headers=headers,
    )
    assert too_much.status_code in (400, 409, 422), too_much.text
    assert "400" in too_much.text, "the refusal has to say what is actually left"

    # A credit of exactly what is left is allowed.
    exact = await client.post(
        f"/v1/api/finance/invoices/{invoice['id']}/credit-notes",
        json={"amount": "400.00", "reason": "Returned"},
        headers=headers,
    )
    assert exact.status_code == 200, exact.text
    assert Decimal(str(exact.json()["balance"])) == Decimal("0.00")


async def test_a_payment_cannot_exceed_what_is_left_after_a_credit(
    client, db_session, make_workspace_user, headers_for
):
    me = make_workspace_user()
    _workspace(db_session, me)
    contact = _contact(db_session, me)
    headers = headers_for(me)

    invoice = await _issued_invoice(client, headers, contact.id, "1000.00")
    credited = await client.post(
        f"/v1/api/finance/invoices/{invoice['id']}/credit-notes",
        json={"amount": "400.00", "reason": "Returned"},
        headers=headers,
    )
    assert credited.status_code == 200, credited.text

    over = await client.post(
        "/v1/api/finance/payments",
        json={
            "invoice_id": invoice["id"],
            "amount": "700.00",
            "method": "cash",
            "payment_date": datetime.now(timezone.utc).date().isoformat(),
        },
        headers=headers,
    )
    assert over.status_code == 400, over.text
    assert "600" in over.text, "the refusal has to say the balance the credit left"

    fits = await client.post(
        "/v1/api/finance/payments",
        json={
            "invoice_id": invoice["id"],
            "amount": "600.00",
            "method": "cash",
            "payment_date": datetime.now(timezone.utc).date().isoformat(),
        },
        headers=headers,
    )
    assert fits.status_code in (200, 201), fits.text
    assert Decimal(str(fits.json()["balance"])) == Decimal("0.00")


async def test_the_credit_note_is_in_the_invoices_currency(
    client, db_session, make_workspace_user, headers_for
):
    """A credit note belongs to the document it credits, not to today's setting."""
    me = make_workspace_user()
    tenant = _workspace(db_session, me, currency="INR")
    contact = _contact(db_session, me)
    headers = headers_for(me)

    invoice = await _issued_invoice(client, headers, contact.id, "1000.00")
    assert invoice["currency"] == "INR"

    tenant.currency = "USD"
    db_session.commit()

    credited = await client.post(
        f"/v1/api/finance/invoices/{invoice['id']}/credit-notes",
        json={"amount": "100.00", "reason": "Returned"},
        headers=headers,
    )
    assert credited.status_code == 200, credited.text
    assert credited.json()["credit_notes"][0]["currency"] == "INR", (
        "the credit note was written in the workspace's new currency, not the invoice's"
    )


async def test_a_draft_and_a_voided_invoice_cannot_be_credited(
    client, db_session, make_workspace_user, headers_for
):
    me = make_workspace_user()
    _workspace(db_session, me)
    contact = _contact(db_session, me)
    headers = headers_for(me)

    draft = await client.post(
        "/v1/api/finance/invoices",
        json={
            "contact_id": contact.id,
            "items": [
                {
                    "description": "Consulting",
                    "quantity": "1",
                    "unit_price": "500.00",
                    "tax_rate_bp": 0,
                }
            ],
        },
        headers=headers,
    )
    assert draft.status_code in (200, 201), draft.text
    on_draft = await client.post(
        f"/v1/api/finance/invoices/{draft.json()['id']}/credit-notes",
        json={"amount": "100.00", "reason": "Returned"},
        headers=headers,
    )
    assert on_draft.status_code in (400, 409, 422), on_draft.text
    assert "draft" in on_draft.text.lower()

    invoice = await _issued_invoice(client, headers, contact.id, "1000.00")
    voided = await client.post(
        f"/v1/api/finance/invoices/{invoice['id']}/void",
        json={"reason": "Issued to the wrong customer"},
        headers=headers,
    )
    assert voided.status_code == 200, voided.text
    on_voided = await client.post(
        f"/v1/api/finance/invoices/{invoice['id']}/credit-notes",
        json={"amount": "100.00", "reason": "Returned"},
        headers=headers,
    )
    assert on_voided.status_code in (400, 409, 422), on_voided.text
    assert "void" in on_voided.text.lower()
