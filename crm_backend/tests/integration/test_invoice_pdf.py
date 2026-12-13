# tests/integration/test_invoice_pdf.py
"""
The invoice as a PDF, which is the file a buyer keeps.

Two things are checked, and they are the two that go wrong:

- **The bytes are a PDF.** A renderer that is installed but missing a font or a
  library writes something that is not a PDF, and the failure shows up as a
  broken attachment rather than an exception.
- **The text says what Rule 46 requires.** The serial, both GSTINs, the place of
  supply, the reverse-charge line, the HSN codes, and the tax columns with the
  amounts. A PDF that renders is not the same as a PDF that is correct.

The library is imported here rather than skipped: a missing WeasyPrint means the
deploy image cannot render, and a skip would report success for a check that
never ran.
"""

from decimal import Decimal

import pytest

pytestmark = pytest.mark.asyncio


def _invoice():
    from app.services.invoice_pdf import PdfInvoice, PdfLine

    return PdfInvoice(
        number="INV/2026-27/0002",
        issued_on="13 Dec 2026, 9:05 pm",
        supplier_name="Northstar Trading Co",
        supplier_address="12 Mount Road, Anna Salai, Chennai, 600002",
        supplier_gstin="33AABCN1234M1Z5",
        recipient_name="Ananya Rao",
        recipient_address="4 Residency Road, Bengaluru 560025",
        recipient_gstin="29AAGCR5678N1Z2",
        place_of_supply="Karnataka",
        reverse_charge=False,
        intra_state=False,
        lines=[
            PdfLine(
                "Brand identity design", "998311", Decimal("2.5"), "HRS",
                Decimal("18000.00"), Decimal("45000.00"), 1800, igst=Decimal("8100.00"),
            ),
            PdfLine(
                "Print collateral", "4911", Decimal("1"), "LOT",
                Decimal("7400.00"), Decimal("7400.00"), 1200, igst=Decimal("888.00"),
            ),
        ],
        subtotal=Decimal("52400.00"),
        igst=Decimal("8988.00"),
        total=Decimal("61388.00"),
    )


async def test_the_renderer_writes_a_pdf():
    try:
        from app.services.invoice_pdf import render_pdf
    except Exception as exc:  # noqa: BLE001 - the message is the point
        pytest.fail(
            "WeasyPrint could not be imported, so the deploy image cannot render an "
            f"invoice: {exc}. The Dockerfile carries the system libraries; CI builds "
            "that image and renders in it."
        )

    pdf = render_pdf(_invoice())
    assert pdf[:5] == b"%PDF-", pdf[:20]
    assert len(pdf) > 2000, len(pdf)


async def test_the_pdf_says_what_rule_46_requires():
    from app.services.invoice_pdf import render_pdf

    pdf = render_pdf(_invoice())

    from pypdf import PdfReader
    from io import BytesIO

    text = "\n".join(page.extract_text() or "" for page in PdfReader(BytesIO(pdf)).pages)

    for required in (
        "INV/2026-27/0002",            # the serial
        "33AABCN1234M1Z5",             # the supplier's GSTIN
        "29AAGCR5678N1Z2",             # the recipient's GSTIN
        "Karnataka",                   # the place of supply, named
        "Reverse charge: No",          # the reverse-charge line
        "998311",                      # HSN or SAC
        "Brand identity design",
        "2.5 HRS",
        "IGST",
        "8,988.00",
        "61,388.00",
        "Payable on receipt.",       # the payment term, which is a real term
        "Authorised signatory",
    ):
        assert required in text, (required, text)


async def test_an_intra_state_invoice_prints_cgst_and_sgst_separately():
    """Rule 46 wants them in separate columns, so the PDF must have both."""
    from app.services.invoice_pdf import PdfInvoice, PdfLine, render_pdf

    invoice = _invoice()
    invoice.intra_state = True
    invoice.igst = Decimal("0")
    invoice.cgst = Decimal("4494.00")
    invoice.sgst = Decimal("4494.00")
    invoice.lines = [
        PdfLine(
            "Brand identity design", "998311", Decimal("2.5"), "HRS",
            Decimal("18000.00"), Decimal("45000.00"), 1800,
            cgst=Decimal("4050.00"), sgst=Decimal("4050.00"),
        )
    ]

    from io import BytesIO

    from pypdf import PdfReader

    text = "\n".join(page.extract_text() or "" for page in PdfReader(BytesIO(render_pdf(invoice))).pages)
    assert "CGST" in text and "SGST" in text
    assert "4,050.00" in text
    assert "IGST" not in text


async def test_the_payment_term_is_the_due_date_when_there_is_one():
    """
    A due date is a term; no due date means payable on receipt.

    Main caught this on a side-by-side: the print view printed a payment term
    and the PDF did not, and a term is not decoration on the document a buyer
    receives.
    """
    from app.services.invoice_pdf import PdfInvoice, render_pdf

    invoice = _invoice()
    invoice.payment_terms = "Payable by 27 Dec 2026."

    from io import BytesIO

    from pypdf import PdfReader

    text = "\n".join(page.extract_text() or "" for page in PdfReader(BytesIO(render_pdf(invoice))).pages)
    assert "Payable by 27 Dec 2026." in text
    assert "Payable on receipt." not in text
