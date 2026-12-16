# tests/integration/test_part_paid_invoice.py
"""
A part-paid invoice is still money owed, everywhere money is counted.

The failure this is written against: the payment path started writing a fifth
status, "partial", and every query that asks "what is owed" still looked for
(issued, sent, overdue). A part-paid invoice therefore showed on no receivables
board, was never chased, never reached the follow-up queue, and was missing from
both report figures - while the customer still owed the balance.

The class is "a status the writer writes and a reader does not read", so this
test checks every reader rather than the one that was noticed.
"""

from datetime import datetime, timedelta, timezone
from decimal import Decimal

import pytest

from app.core.invoice_status import PARTIAL
from app.models.crm import Contact
from app.models.finance import Invoice

pytestmark = pytest.mark.asyncio


def _workspace(db, user):
    from app.models.tenant import Tenant

    tenant = db.query(Tenant).filter(Tenant.id == user.tenant_id).one()
    tenant.legal_name = "Northstar Trading"
    tenant.gstin = "33AABCN1234M1ZO"
    tenant.state_code = "33"
    tenant.address_line1 = "12 Mount Road"
    tenant.city = "Chennai"
    tenant.postal_code = "600002"
    tenant.currency = "INR"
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


async def test_a_part_paid_invoice_counts_as_invoiced_and_as_owed(
    client, db_session, make_workspace_user, headers_for
):
    me = make_workspace_user()
    _workspace(db_session, me)
    contact = _contact(db_session, me)
    headers = headers_for(me)

    # Past due, so dunning has a reason to chase the balance.
    invoice = await _issued_invoice(client, headers, contact.id, "3360.00", due_days=-5)
    paid = await client.post(
        "/v1/api/finance/payments",
        json={
            "invoice_id": invoice["id"],
            "amount": "330.00",
            "method": "cash",
            "payment_date": datetime.now(timezone.utc).date().isoformat(),
        },
        headers=headers,
    )
    assert paid.status_code in (200, 201), paid.text

    db_session.expire_all()
    stored = db_session.query(Invoice).filter(Invoice.id == invoice["id"]).one()
    assert stored.status == PARTIAL, "the payment path writes partial"

    # The report counts the invoice as invoiced money, and the balance as owed.
    summary = (await client.get("/v1/api/analytics/sales-summary", headers=headers)).json()
    assert summary["this_month"]["invoiced_cents"] == 336000
    assert summary["receivables"]["total_cents"] == 303000
    assert summary["receivables"]["invoice_count"] == 1

    # The receivables board lists it, for the balance and not the total.
    board = await client.get("/v1/api/finance/receivables", headers=headers)
    assert board.status_code == 200, board.text
    rows = board.json().get("invoices") or board.json().get("rows") or []
    assert len(rows) == 1, f"the part-paid invoice is not on the receivables board: {board.json()}"
    assert Decimal("3030.00") == Decimal(str(rows[0].get("outstanding")))

    # Dunning has it in its plan, because the balance is still owed.
    turned_on = await client.patch(
        "/v1/api/finance/dunning", json={"enabled": True}, headers=headers
    )
    assert turned_on.status_code == 200, turned_on.text
    plan = await client.get("/v1/api/finance/dunning", headers=headers)
    assert plan.status_code == 200, plan.text
    assert str(invoice["id"]) in plan.text


async def test_a_draft_cannot_be_paid(client, db_session, make_workspace_user, headers_for):
    """
    Money against a draft is money against a document that does not exist.

    A draft has no number, no tax document and no place in the register. Taking
    a payment flipped it to partial, so the workspace held cash against an
    invoice it would never show as issued.
    """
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
                    "description": "Not issued yet",
                    "quantity": "1",
                    "unit_price": "500.00",
                    "hsn_sac": "998311",
                    "unit": "HRS",
                    "tax_rate_bp": 0,
                }
            ],
        },
        headers=headers,
    )
    assert draft.status_code in (200, 201), draft.text

    refused = await client.post(
        "/v1/api/finance/payments",
        json={
            "invoice_id": draft.json()["id"],
            "amount": "100.00",
            "method": "cash",
            "payment_date": datetime.now(timezone.utc).date().isoformat(),
        },
        headers=headers,
    )

    assert refused.status_code == 400
    assert "draft" in refused.text.lower()
