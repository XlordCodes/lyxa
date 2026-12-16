# tests/integration/money_fixtures.py
"""
An invoice that can legally take a payment.

A draft is not money: it has no serial and no tax document, so the product
refuses a payment against one (``FinanceService.process_payment``). Every test
that records a payment therefore needs an *issued* invoice, and this is the one
place that builds one, through the same route a user goes through rather than by
writing a status into the database.

The lines are zero-rated, so the invoice total is exactly the amount the test
asks for and a test that pays the total still lands on ``paid``.
"""

from sqlalchemy.orm import Session

from app.models.crm import Contact
from app.models.tenant import Tenant


def make_it_a_gst_workspace(db: Session, tenant_id: int, contact: Contact) -> None:
    """A workspace that can issue: its own tax identity and a customer state."""
    tenant = db.get(Tenant, tenant_id)
    tenant.legal_name = tenant.legal_name or "Invariant Trading"
    tenant.gstin = "33AABCN1234M1Z5"
    tenant.state_code = "33"
    tenant.address_line1 = tenant.address_line1 or "12 Mount Road"
    # Issuing is rupees only; a workspace on another currency is refused.
    tenant.currency = "INR"
    contact.billing_state_code = contact.billing_state_code or "29"
    db.commit()


async def issue_invoice_for_payment(
    client,
    headers: dict,
    db: Session,
    tenant_id: int,
    contact_id: int,
    amount: str = "100.00",
) -> int:
    """Issue a zero-rated invoice for exactly ``amount`` and return its id."""
    contact = db.get(Contact, contact_id)
    make_it_a_gst_workspace(db, tenant_id, contact)

    response = await client.post(
        "/v1/api/finance/invoices/issue",
        json={
            "contact_id": contact_id,
            "items": [
                {
                    "description": "Widget",
                    "quantity": 1,
                    "unit_price": amount,
                    "hsn_sac": "998311",
                    "unit": "NOS",
                    "tax_rate_bp": 0,
                }
            ],
        },
        headers=headers,
    )
    assert response.status_code == 201, response.text
    return response.json()["id"]
