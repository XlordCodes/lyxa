# tests/integration/test_sales_summary_from_issued_invoices.py
"""
The sales report, against rows written through the real issue path.

The failure this is written against is a report that is confidently wrong: it
counted drafts as invoiced money, and it looked for open invoices under statuses
the product has never written, so the whole money-owed block was dead while
Rs 22,420 sat genuinely outstanding in the receivables list.

Every number here comes from invoices issued through POST /finance/invoices/issue
and read back from the database, not from rows built by hand to match the query.
"""

from datetime import datetime, timedelta, timezone
from decimal import Decimal

import pytest
from sqlalchemy.orm import Session

from app.models.crm import Contact
from app.models.finance import Invoice

pytestmark = pytest.mark.asyncio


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


def _contact(db: Session, user) -> Contact:
    contact = Contact(
        tenant_id=user.tenant_id,
        name="Ananya Rao",
        owner_id=user.id,
        gstin="29AAGCR5678N1Z2",
        billing_state_code="29",
        billing_address="4 Residency Road, Bengaluru",
    )
    db.add(contact)
    db.commit()
    db.refresh(contact)
    return contact


async def _issue(client, headers, contact_id: int, amount: str, due_date=None):
    body = {
        "contact_id": contact_id,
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
    }
    if due_date is not None:
        body["due_date"] = due_date
    return await client.post("/v1/api/finance/invoices/issue", json=body, headers=headers)


async def test_the_report_counts_only_issued_invoices_and_ages_them_by_due_date(
    client, db_session, make_workspace_user, headers_for
):
    me = make_workspace_user()
    _workspace(db_session, me)
    contact = _contact(db_session, me)
    headers = headers_for(me)
    now = datetime.now(timezone.utc)

    # 1. Issued, thirty days past due.
    late = await _issue(
        client, headers, contact.id, "1000.00", (now - timedelta(days=30)).isoformat()
    )
    assert late.status_code == 201, late.text

    # 2. Issued, due tomorrow.
    soon = await _issue(
        client, headers, contact.id, "500.00", (now + timedelta(days=1)).isoformat()
    )
    assert soon.status_code == 201, soon.text

    # 3. A draft. It is not money and must not appear in either number.
    draft = await client.post(
        "/v1/api/finance/invoices",
        json={
            "contact_id": contact.id,
            "items": [
                {
                    "description": "Not sent yet",
                    "quantity": "1",
                    "unit_price": "9000.00",
                    "hsn_sac": "998311",
                    "unit": "HRS",
                    "tax_rate_bp": 0,
                }
            ],
        },
        headers=headers,
    )
    assert draft.status_code in (200, 201), draft.text

    # The due date survives the round trip through the database, which is what
    # dunning and the aging buckets read.
    db_session.expire_all()
    stored = db_session.query(Invoice).filter(Invoice.id == late.json()["id"]).one()
    assert stored.due_date is not None
    assert stored.status == "issued"

    summary = (await client.get("/v1/api/analytics/sales-summary", headers=headers)).json()

    # Invoiced this month: 1000 + 500, and not the 9000 draft.
    assert summary["this_month"]["invoiced_cents"] == 150000

    # Owed: both issued invoices, aged by their own due dates.
    receivables = summary["receivables"]
    assert receivables["invoice_count"] == 2
    assert receivables["total_cents"] == 150000
    assert receivables["days_1_30_cents"] == 100000
    assert receivables["current_cents"] == 50000
