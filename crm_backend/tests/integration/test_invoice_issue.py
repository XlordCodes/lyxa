# tests/integration/test_invoice_issue.py
"""
Issuing an invoice: the serial, the split, and the refusals.

Rule 46 fixes the field list, so what these tests pin down is the arithmetic and
the four ways an issue must refuse rather than guess:

- the serial comes from one statement, so consecutive issues never share one and
  a refused issue burns none;
- the split is decided by the place of supply, which for goods is where the
  goods go;
- a customer with no state is refused, never assumed intra-state;
- a workspace without its own tax identity cannot issue at all;
- the printed lines add up to the printed total, to the paisa.
"""

from datetime import datetime, timezone
from decimal import Decimal

import pytest

from app.models.crm import Contact
from app.models.finance import InvoiceItem
from app.services import invoice_issue
from app.services.invoice_issue import IssueLine, IssueRefused

pytestmark = pytest.mark.asyncio

MOMENT = datetime(2026, 12, 13, 10, 0, tzinfo=timezone.utc)


def _workspace(db, user, **overrides):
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


def _contact(db, user, **overrides):
    fields = dict(
        tenant_id=user.tenant_id,
        name="Ananya Rao",
        owner_id=user.id,
        gstin="29AAGCR5678N1Z2",
        billing_state_code="29",
        billing_address="4 Residency Road, Bengaluru",
    )
    fields.update(overrides)
    contact = Contact(**fields)
    db.add(contact)
    db.commit()
    db.refresh(contact)
    return contact


def _lines(rate=1800, quantity="2", price="500.00", count=1):
    return [
        IssueLine(
            description=f"Consulting {i}",
            quantity=Decimal(quantity),
            unit_price=Decimal(price),
            hsn_sac="998311",
            unit="HRS",
            tax_rate_bp=rate,
        )
        for i in range(count)
    ]


async def test_two_issues_get_consecutive_numbers_and_the_second_is_two(
    db_session, make_workspace_user
):
    me = make_workspace_user()
    _workspace(db_session, me)
    contact = _contact(db_session, me)

    first = invoice_issue.issue(db_session, me.tenant_id, contact.id, _lines(), now=MOMENT)
    second = invoice_issue.issue(db_session, me.tenant_id, contact.id, _lines(), now=MOMENT)

    assert first.invoice_number.endswith("/0001"), first.invoice_number
    assert second.invoice_number.endswith("/0002"), second.invoice_number
    assert first.financial_year == "2026-27"
    assert len(first.invoice_number) <= 16


async def test_a_refused_issue_burns_no_number(db_session, make_workspace_user):
    """A refusal happens before the counter moves, so the next invoice is 0001."""
    me = make_workspace_user()
    _workspace(db_session, me)
    no_state = _contact(db_session, me, name="No State", billing_state_code=None)

    with pytest.raises(IssueRefused):
        invoice_issue.issue(db_session, me.tenant_id, no_state.id, _lines(), now=MOMENT)
    db_session.rollback()

    contact = _contact(db_session, me, name="Has State")
    invoice = invoice_issue.issue(db_session, me.tenant_id, contact.id, _lines(), now=MOMENT)
    assert invoice.invoice_number.endswith("/0001"), invoice.invoice_number


async def test_an_inter_state_sale_is_igst_and_an_intra_state_sale_is_cgst_sgst(
    db_session, make_workspace_user
):
    """The workspace is in Tamil Nadu; Karnataka is another state, TN is not."""
    me = make_workspace_user()
    _workspace(db_session, me)
    outside = _contact(db_session, me, name="Karnataka buyer")

    inter = invoice_issue.issue(db_session, me.tenant_id, outside.id, _lines(), now=MOMENT)
    inter_line = db_session.query(InvoiceItem).filter(InvoiceItem.invoice_id == inter.id).one()
    assert inter.tax_treatment == "inter_state"
    assert inter_line.igst_amount == Decimal("180.00")
    assert inter_line.cgst_amount is None and inter_line.sgst_amount is None

    inside = _contact(
        db_session,
        me,
        name="Chennai buyer",
        billing_state_code="33",
        shipping_state_code="33",
    )
    intra = invoice_issue.issue(db_session, me.tenant_id, inside.id, _lines(), now=MOMENT)
    intra_line = db_session.query(InvoiceItem).filter(InvoiceItem.invoice_id == intra.id).one()
    assert intra.tax_treatment == "intra_state"
    assert intra_line.cgst_amount == Decimal("90.00")
    assert intra_line.sgst_amount == Decimal("90.00")
    assert intra_line.igst_amount is None


async def test_the_delivery_state_decides_for_goods(db_session, make_workspace_user):
    """Billed in Chennai, delivered to Bengaluru: the tax is IGST, not CGST."""
    me = make_workspace_user()
    _workspace(db_session, me)
    contact = _contact(
        db_session,
        me,
        billing_state_code="33",
        shipping_state_code="29",
        shipping_address="4 Residency Road, Bengaluru",
    )

    invoice = invoice_issue.issue(db_session, me.tenant_id, contact.id, _lines(), now=MOMENT)
    assert invoice.place_of_supply_state_code == "29"
    # Rule 46 wants the state named beside the code on an inter-state invoice.
    assert invoice.place_of_supply_state_name == "Karnataka"
    assert invoice.tax_treatment == "inter_state"


async def test_a_customer_with_no_state_is_refused_not_assumed(
    db_session, make_workspace_user
):
    me = make_workspace_user()
    _workspace(db_session, me)
    contact = _contact(db_session, me, billing_state_code=None)

    with pytest.raises(IssueRefused) as refused:
        invoice_issue.issue(db_session, me.tenant_id, contact.id, _lines(), now=MOMENT)
    assert "place of supply" in str(refused.value)
    db_session.rollback()


async def test_a_workspace_without_its_own_tax_identity_cannot_issue(
    db_session, make_workspace_user
):
    me = make_workspace_user()
    _workspace(db_session, me, gstin=None)
    contact = _contact(db_session, me)

    with pytest.raises(IssueRefused) as refused:
        invoice_issue.issue(db_session, me.tenant_id, contact.id, _lines(), now=MOMENT)
    assert "GSTIN" in str(refused.value)
    db_session.rollback()


async def test_the_lines_add_up_to_the_total_to_the_paisa(db_session, make_workspace_user):
    """
    Three equal lines at 5%: 999.99 taxed at 5% is 50.00.

    Each line on its own rounds to 16.67 and three of those make 50.01, a paisa
    more than the invoice. Rounding only the total leaves lines that do not add
    up to it. The largest-remainder allocation keeps both true.
    """
    me = make_workspace_user()
    _workspace(db_session, me)
    contact = _contact(db_session, me)
    lines = [
        IssueLine("A", Decimal("1"), Decimal("333.33"), "998311", "HRS", 500),
        IssueLine("B", Decimal("1"), Decimal("333.33"), "998311", "HRS", 500),
        IssueLine("C", Decimal("1"), Decimal("333.33"), "998311", "HRS", 500),
    ]

    invoice = invoice_issue.issue(db_session, me.tenant_id, contact.id, lines, now=MOMENT)
    items = (
        db_session.query(InvoiceItem).filter(InvoiceItem.invoice_id == invoice.id).all()
    )

    line_tax = sum(
        (item.cgst_amount or Decimal("0"))
        + (item.sgst_amount or Decimal("0"))
        + (item.igst_amount or Decimal("0"))
        for item in items
    )
    assert line_tax == invoice.tax_total, (line_tax, invoice.tax_total)
    assert invoice.subtotal == Decimal("999.99")
    assert invoice.tax_total == Decimal("50.00")
    assert invoice.total_amount == Decimal("1049.99")


async def test_an_issued_invoice_keeps_the_identity_it_was_issued_under(
    db_session, make_workspace_user
):
    """
    The supplier identity stays editable, and the invoice does not move with it.

    This used to assert the opposite: the workspace's GSTIN and state were frozen
    after the first invoice, which made a typo a permanent support case. The
    invoice now carries the supplier details it was issued under, so the
    workspace can correct itself and the document already in a customer's hands
    still says what it said.
    """
    me = make_workspace_user()
    tenant = _workspace(db_session, me)
    contact = _contact(db_session, me)

    invoice = invoice_issue.issue(db_session, me.tenant_id, contact.id, _lines(), now=MOMENT)
    assert invoice.issuer_gstin == "33AABCN1234M1Z5"

    # The business moves and corrects its address afterwards.
    tenant.gstin = "29AAGCR5678N1Z2"
    tenant.address_line1 = "9 New Street"
    db_session.commit()
    db_session.refresh(invoice)

    assert invoice.issuer_gstin == "33AABCN1234M1Z5"
    assert invoice.issuer_address and "12 Mount Road" in invoice.issuer_address


async def test_a_line_the_answer_cannot_serialise_leaves_no_invoice_and_no_serial(
    client, db_session, make_workspace_user, headers_for
):
    """
    A failed issue must not consume a GST serial.

    Issuing with a two-character line description used to accept the request,
    write and commit the invoice, and then fail while serialising the answer: the
    caller saw a 500, and the workspace held an issued invoice with a real serial
    that nobody could see or void. A retry produced another one.
    """
    from app.models.finance import Invoice
    from app.models.tenant import Tenant

    me = make_workspace_user()
    tenant = _workspace(db_session, me)
    contact = _contact(db_session, me)
    serial_before = tenant.next_invoice_serial

    refused = await client.post(
        "/v1/api/finance/invoices/issue",
        json={
            "contact_id": contact.id,
            "items": [
                {
                    "description": "AB",
                    "quantity": "1",
                    "unit_price": "100.00",
                    "hsn_sac": "998311",
                    "unit": "HRS",
                    "tax_rate_bp": 1800,
                }
            ],
        },
        headers=headers_for(me),
    )

    assert refused.status_code == 422, refused.text

    db_session.expire_all()
    assert db_session.query(Invoice).filter(Invoice.tenant_id == me.tenant_id).count() == 0
    after = db_session.query(Tenant).filter(Tenant.id == me.tenant_id).one()
    assert after.next_invoice_serial == serial_before, "a refused issue must not burn a serial"


async def test_issuing_an_invoice_leaves_a_row_saying_it_was_issued(
    db_session, make_workspace_user
):
    """
    The trail says the invoice was issued, not only that it was drafted.

    Until this, the only audit row an issued invoice had was the "create" from
    its draft: a money document that exists with nothing recording the act that
    put it in the books. Read back from the database, because the point is the
    row, not the answer.
    """
    from app.models.audit import AuditLog

    me = make_workspace_user()
    _workspace(db_session, me)
    contact = _contact(db_session, me)

    invoice = invoice_issue.issue(
        db_session, me.tenant_id, contact.id, _lines(), actor_id=me.id, now=MOMENT
    )

    rows = (
        db_session.query(AuditLog)
        .filter(
            AuditLog.tenant_id == me.tenant_id,
            AuditLog.entity == "Invoice",
            AuditLog.entity_id == invoice.id,
            AuditLog.action == "issue",
        )
        .all()
    )
    assert len(rows) == 1, [row.action for row in rows]
    assert rows[0].actor_id == me.id
    assert rows[0].changes["number"] == invoice.invoice_number
