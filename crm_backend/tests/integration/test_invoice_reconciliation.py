# tests/integration/test_invoice_reconciliation.py
"""
Twenty invoices, each compared with its own rows to the paise.

Two invoices were covered before this. A tax engine can be right on two and wrong
on the twentieth: a half paise that lands on a boundary, a rate group that gets
one line's rounding, a fractional quantity that multiplies into a fraction of a
paisa. So this issues a batch across the cases that actually differ and checks
each one twice - the arithmetic the law states, and the numbers a buyer reads in
the PDF.

The arithmetic here is computed independently of the service: each line's taxable
value is the rounded product of its quantity and price, and each rate group's tax
is the rate applied to that group's summed taxable value, rounded once. Those are
the rules, not a copy of the implementation.

What the product does not have: a discount column and a credit note. A discounted
line is a reduced unit price, which the batch covers, and a cancelled invoice is
the nearest thing to a credit note, which the batch also covers.
"""

from datetime import datetime, timezone
from decimal import Decimal, ROUND_HALF_UP

import pytest

from app.models.crm import Contact
from app.models.finance import InvoiceItem
from app.services import invoice_issue
from app.services.invoice_issue import IssueLine

pytestmark = pytest.mark.asyncio

MOMENT = datetime(2026, 12, 13, 10, 0, tzinfo=timezone.utc)
CENT = Decimal("0.01")


def _money(value) -> Decimal:
    return Decimal(value).quantize(CENT, rounding=ROUND_HALF_UP)


def _workspace(db, user):
    from app.models.tenant import Tenant

    tenant = db.query(Tenant).filter(Tenant.id == user.tenant_id).one()
    tenant.legal_name = "Northstar Trading"
    tenant.gstin = "33AABCN1234M1Z5"
    tenant.state_code = "33"
    tenant.address_line1 = "12 Mount Road"
    tenant.city = "Chennai"
    tenant.currency = "INR"
    db.commit()
    db.refresh(tenant)
    return tenant


def _buyer(db, user, name, state_code):
    contact = Contact(
        tenant_id=user.tenant_id,
        name=name,
        owner_id=user.id,
        gstin="29AAGCR5678N1Z2" if state_code != "33" else "33AAGCR5678N1Z9",
        billing_state_code=state_code,
        billing_address="Somewhere",
    )
    db.add(contact)
    db.commit()
    db.refresh(contact)
    return contact


#: (label, buyer state, lines as (description, quantity, unit price, rate bp))
CASES = [
    ("inter, one line, 18%", "29", [("Consulting", "1", "1000.00", 1800)]),
    ("intra, one line, 18%", "33", [("Consulting", "1", "1000.00", 1800)]),
    ("inter, 2.5 hours", "29", [("Design", "2.5", "1800.00", 1800)]),
    ("intra, 2.5 hours", "33", [("Design", "2.5", "1800.00", 1800)]),
    ("inter, paise price", "29", [("Retainer", "1", "1234.56", 1800)]),
    ("intra, paise price", "33", [("Retainer", "1", "1234.56", 1800)]),
    ("inter, half paise boundary", "29", [("Sample", "1.5", "33.33", 1800)]),
    ("intra, half paise boundary", "33", [("Sample", "1.5", "33.33", 1800)]),
    ("inter, zero rated", "29", [("Export advisory", "1", "5000.00", 0)]),
    ("intra, zero rated", "33", [("Export advisory", "1", "5000.00", 0)]),
    ("inter, 5%", "29", [("Essential", "3", "199.99", 500)]),
    ("intra, 5%", "33", [("Essential", "3", "199.99", 500)]),
    ("inter, 12%", "29", [("Works", "1", "7777.77", 1200)]),
    ("intra, 28%", "33", [("Luxury", "1", "999.99", 2800)]),
    (
        "inter, two rates",
        "29",
        [("Consulting", "1", "1000.00", 1800), ("Printing", "1", "500.00", 1200)],
    ),
    (
        "intra, two rates",
        "33",
        [("Consulting", "1", "1000.00", 1800), ("Printing", "1", "500.00", 1200)],
    ),
    (
        "inter, three lines same rate",
        "29",
        [("A", "1", "333.33", 1800), ("B", "1", "333.33", 1800), ("C", "1", "333.34", 1800)],
    ),
    (
        "intra, three lines same rate",
        "33",
        [("A", "1", "333.33", 1800), ("B", "1", "333.33", 1800), ("C", "1", "333.34", 1800)],
    ),
    ("inter, discounted line", "29", [("Discounted retainer", "1", "800.00", 1800)]),
    ("intra, discounted line", "33", [("Discounted retainer", "1", "800.00", 1800)]),
]


def _pdf_text(pdf: bytes) -> str:
    from io import BytesIO

    from pypdf import PdfReader

    return "\n".join(page.extract_text() or "" for page in PdfReader(BytesIO(pdf)).pages)


async def test_twenty_invoices_match_their_rows_and_their_pdf(db_session, make_workspace_user):
    from app.services import invoice_email, invoice_pdf

    me = make_workspace_user()
    tenant = _workspace(db_session, me)
    buyers = {
        "29": _buyer(db_session, me, "Karnataka buyer", "29"),
        "33": _buyer(db_session, me, "Chennai buyer", "33"),
    }

    assert len(CASES) == 20

    for label, state, raw_lines in CASES:
        lines = [
            IssueLine(
                description=description,
                quantity=Decimal(quantity),
                unit_price=Decimal(price),
                hsn_sac="998311",
                unit="HRS",
                tax_rate_bp=rate,
            )
            for description, quantity, price, rate in raw_lines
        ]
        invoice = invoice_issue.issue(
            db_session, me.tenant_id, buyers[state].id, lines, now=MOMENT
        )
        db_session.refresh(invoice)
        items = (
            db_session.query(InvoiceItem)
            .filter(InvoiceItem.invoice_id == invoice.id)
            .order_by(InvoiceItem.id)
            .all()
        )
        assert len(items) == len(raw_lines), label

        # 1. The law's arithmetic, computed here rather than read back.
        taxable_by_rate: dict[int, Decimal] = {}
        for item, raw in zip(items, raw_lines):
            expected_taxable = _money(Decimal(raw[1]) * Decimal(raw[2]))
            assert Decimal(item.taxable_value) == expected_taxable, (label, item.description)
            taxable_by_rate[item.tax_rate_bp] = (
                taxable_by_rate.get(item.tax_rate_bp, Decimal("0")) + expected_taxable
            )

        subtotal = sum(taxable_by_rate.values(), start=Decimal("0"))
        assert Decimal(invoice.subtotal) == subtotal, label

        tax_total = Decimal("0")
        for rate, group_taxable in taxable_by_rate.items():
            group_tax = _money(group_taxable * Decimal(rate) / Decimal(10000))
            tax_total += group_tax

            # The printed line taxes for this rate must add up to the group tax,
            # which is the rate applied once to the group's summed value.
            line_taxes = [
                Decimal(
                    (item.cgst_amount or 0) + (item.sgst_amount or 0) + (item.igst_amount or 0)
                )
                for item in items
                if item.tax_rate_bp == rate
            ]
            assert sum(line_taxes, start=Decimal("0")) == group_tax, (label, rate)

            if state == "33":
                for item in items:
                    if item.tax_rate_bp != rate:
                        continue
                    # Each line's halves are equal to within a paisa.
                    assert abs(Decimal(item.cgst_amount or 0) - Decimal(item.sgst_amount or 0)) <= CENT
            else:
                assert all(item.igst_amount is not None for item in items if item.tax_rate_bp == rate)

        assert Decimal(invoice.total_amount) == subtotal + tax_total, (label, invoice.total_amount)

        # 2. The PDF a buyer keeps says the same numbers.
        document = invoice_email._document(db_session, tenant, invoice)
        text = _pdf_text(invoice_pdf.render_pdf(document))

        printed = {invoice_pdf._money(subtotal), invoice_pdf._money(invoice.total_amount)}
        for item in items:
            printed.add(invoice_pdf._money(Decimal(item.taxable_value)))
            for amount in (item.cgst_amount, item.sgst_amount, item.igst_amount):
                if amount is not None:
                    printed.add(invoice_pdf._money(Decimal(amount)))
        for figure in printed:
            assert figure in text, (label, figure, text)


async def test_a_cancelled_invoice_still_adds_up(db_session, make_workspace_user):
    """The nearest thing this product has to a credit note: the row is voided."""
    from app.services import invoice_email, invoice_pdf

    me = make_workspace_user()
    tenant = _workspace(db_session, me)
    buyer = _buyer(db_session, me, "Karnataka buyer", "29")

    invoice = invoice_issue.issue(
        db_session,
        me.tenant_id,
        buyer.id,
        [
            IssueLine(
                description="Cancelled work",
                quantity=Decimal("1"),
                unit_price=Decimal("4242.42"),
                hsn_sac="998311",
                unit="HRS",
                tax_rate_bp=1800,
            )
        ],
        now=MOMENT,
    )
    invoice.cancelled_at = MOMENT
    invoice.void_reason = "Raised against the wrong buyer"
    db_session.commit()
    db_session.refresh(invoice)

    item = db_session.query(InvoiceItem).filter(InvoiceItem.invoice_id == invoice.id).one()
    assert Decimal(item.igst_amount) == _money(Decimal(item.taxable_value) * Decimal("0.18"))
    assert Decimal(invoice.total_amount) == Decimal(invoice.subtotal) + Decimal(item.igst_amount)

    document = invoice_email._document(db_session, tenant, invoice)
    text = _pdf_text(invoice_pdf.render_pdf(document))
    assert "Cancelled" in text
    assert invoice_pdf._money(Decimal(invoice.total_amount)) in text
