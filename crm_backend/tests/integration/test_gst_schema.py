# tests/integration/test_gst_schema.py
"""
The GST columns exist and the two rules the database itself keeps.

This is the data half of the GST work: nothing issues an invoice yet, so what
there is to prove is that the shape is right and that the two rules which must
hold whatever the service does are enforced by the database.

Those two rules are the serial number and the line quantity:

- A serial is unique per workspace per financial year. A service can be raced;
  a unique index cannot.
- An imported invoice has no serial of ours, and two of them must not collide.
- Rule 46 caps the serial at 16 characters, and a column width is not a rule
  anybody can read, so there is a check constraint too.
"""

import pytest
from sqlalchemy.exc import DataError, IntegrityError

from app.models.crm import Contact
from app.models.finance import Invoice, InvoiceItem

pytestmark = pytest.mark.asyncio


def _contact(db, user, name="Ananya Rao"):
    contact = Contact(tenant_id=user.tenant_id, name=name, owner_id=user.id)
    db.add(contact)
    db.commit()
    db.refresh(contact)
    return contact


def _invoice(db, user, contact, **overrides):
    fields = dict(tenant_id=user.tenant_id, contact_id=contact.id, total_amount=1180, currency="INR")
    fields.update(overrides)
    invoice = Invoice(**fields)
    db.add(invoice)
    db.commit()
    db.refresh(invoice)
    return invoice


async def test_a_serial_is_unique_per_workspace_per_financial_year(
    db_session, make_workspace_user
):
    """Two documents with one number is a document a buyer can point at."""
    me = make_workspace_user()
    contact = _contact(db_session, me)

    _invoice(
        db_session, me, contact, invoice_number="INV/2026-27/0001", financial_year="2026-27"
    )
    with pytest.raises(IntegrityError):
        _invoice(
            db_session, me, contact, invoice_number="INV/2026-27/0001", financial_year="2026-27"
        )
    db_session.rollback()


async def test_the_same_number_in_another_year_or_workspace_is_a_different_serial(
    db_session, make_workspace_user
):
    """
    The series restarts each financial year, and a second workspace has its own.

    Both are the same index seen from the other side: if either passed, the
    number would not identify a document.
    """
    me = make_workspace_user()
    other = make_workspace_user(name="Other")
    contact = _contact(db_session, me)
    other_contact = _contact(db_session, other, name="Vikram Shetty")

    _invoice(
        db_session, me, contact, invoice_number="INV/2026-27/0001", financial_year="2026-27"
    )
    _invoice(
        db_session, me, contact, invoice_number="INV/2026-27/0001", financial_year="2027-28"
    )
    _invoice(
        db_session, other, other_contact, invoice_number="INV/2026-27/0001", financial_year="2026-27"
    )

    # Read them back rather than trusting the inserts: three documents, one number,
    # and the pair that tells them apart is (workspace, year) - not the number.
    # Scoped to the two workspaces this test made: the suite runs its slices in
    # parallel against one database, and another test's invoice with the same
    # number is not this test's business - reading every row with that number made
    # this pass alone and fail in the gate.
    rows = (
        db_session.query(Invoice.tenant_id, Invoice.financial_year)
        .filter(
            Invoice.invoice_number == "INV/2026-27/0001",
            Invoice.tenant_id.in_([me.tenant_id, other.tenant_id]),
        )
        .all()
    )
    assert len(rows) == 3, (
        "the same number did not survive in another financial year and another "
        f"workspace, so it is not scoped to either (rows: {rows})"
    )
    assert len(set(rows)) == 3, f"two of the three documents share a workspace and year: {rows}"
    assert {row.tenant_id for row in rows} == {me.tenant_id, other.tenant_id}

    # And the other side of the same index: the same year in the same workspace is
    # the one pair that may not repeat.
    with pytest.raises(IntegrityError):
        _invoice(
            db_session, me, contact, invoice_number="INV/2026-27/0001", financial_year="2026-27"
        )
    db_session.rollback()


async def test_two_imported_invoices_do_not_collide_on_a_missing_serial(
    db_session, make_workspace_user
):
    """An invoice that carries somebody else's document has no serial of ours."""
    me = make_workspace_user()
    contact = _contact(db_session, me)

    _invoice(db_session, me, contact, document_number="A-1", document_issuer="ClearTax")
    _invoice(db_session, me, contact, document_number="A-2", document_issuer="ClearTax")


async def test_a_serial_longer_than_sixteen_characters_is_refused(
    db_session, make_workspace_user
):
    """
    Rule 46 caps the serial at 16 characters, whatever the service passes.

    The column width is the rule, which is why this is a DataError and not an
    integrity error: varchar(16) refuses the value before any check could.
    """
    me = make_workspace_user()
    contact = _contact(db_session, me)

    with pytest.raises(DataError):
        _invoice(
            db_session,
            me,
            contact,
            invoice_number="INV/2026-27/00000001",
            financial_year="2026-27",
        )
    db_session.rollback()


async def test_a_line_can_be_two_and_a_half_of_something(db_session, make_workspace_user):
    """
    Quantity is a decimal, because two and a half hours is a real line.

    The column was an integer, which could not say it, and GST asks for the
    quantity and the unit on the document.
    """
    me = make_workspace_user()
    contact = _contact(db_session, me)
    invoice = _invoice(db_session, me, contact)

    item = InvoiceItem(
        invoice_id=invoice.id,
        tenant_id=me.tenant_id,
        description="Consulting",
        quantity="2.500",
        unit_price="500.00",
        hsn_sac="998311",
        unit="HRS",
        taxable_value="1250.00",
        tax_rate_bp=1800,
        cgst_amount="112.50",
        sgst_amount="112.50",
        igst_amount=None,
    )
    db_session.add(item)
    db_session.commit()
    db_session.refresh(item)

    assert str(item.quantity) == "2.500"
    assert item.tax_rate_bp == 1800


async def test_an_issued_invoice_refuses_a_document_from_elsewhere(
    db_session, make_workspace_user, client, headers_for
):
    """
    One invoice, one number.

    An invoice we issued carries a serial of ours. Attaching an uploaded
    document to it would leave a record quoting two numbers, and the buyer
    holding the one we did not issue.
    """
    from app.services import invoice_issue
    from app.services.finance_service import FinanceService
    from app.services.invoice_issue import IssueLine
    from decimal import Decimal as D
    from datetime import datetime, timezone
    from app.models.tenant import Tenant

    me = make_workspace_user()
    tenant = db_session.query(Tenant).filter(Tenant.id == me.tenant_id).one()
    tenant.legal_name = "Lyxa Trading"
    tenant.gstin = "33AABCN1234M1Z5"
    tenant.state_code = "33"
    tenant.address_line1 = "12 Mount Road"
    tenant.currency = "INR"
    db_session.commit()

    contact = _contact(db_session, me)
    contact.billing_state_code = "29"
    db_session.commit()
    invoice = invoice_issue.issue(
        db_session,
        me.tenant_id,
        contact.id,
        [IssueLine("Consulting", D("1"), D("1000.00"), "998311", "HRS", 1800)],
        now=datetime(2026, 12, 13, 10, 0, tzinfo=timezone.utc),
    )

    upload = await client.post(
        "/v1/api/files",
        files={"file": ("tally.pdf", b"%PDF-1.4 test", "application/pdf")},
        headers=headers_for(me),
    )
    assert upload.status_code == 201, upload.text

    with pytest.raises(ValueError) as refused:
        FinanceService(db_session).attach_document(
            me.tenant_id,
            invoice.id,
            file_id=upload.json()["id"],
            issuer="Tally Solutions",
            number="TAL/2026-27/0042",
            document_date="2026-12-01",
        )
    assert "already" in str(refused.value)
