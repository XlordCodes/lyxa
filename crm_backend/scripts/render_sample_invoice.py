# scripts/render_sample_invoice.py
"""
Render one invoice to a PDF and say how big it is.

Run inside the deploy image by CI, which is the only place this proves anything:
a renderer that works on a developer's laptop and not in the image is a broken
attachment in production, and the failure is silent until a customer opens it.

Exits non-zero if the bytes are not a PDF, so the job fails rather than printing
a reassuring line over a broken file.
"""

import os
import sys
from decimal import Decimal as D

# Run from the repository root or from /code in the image: either way, the app
# package is one directory up from this script.
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from app.services.invoice_pdf import PdfInvoice, PdfLine, render_pdf


def sample() -> PdfInvoice:
    return PdfInvoice(
        number="INV/2026-27/0001",
        issued_on="13 Dec 2026",
        supplier_name="Northstar Trading Co",
        supplier_address="12 Mount Road, Chennai",
        supplier_gstin="33AABCN1234M1Z5",
        recipient_name="Ananya Rao",
        recipient_address="4 Residency Road, Bengaluru",
        recipient_gstin="29AAGCR5678N1Z2",
        place_of_supply="Karnataka",
        reverse_charge=False,
        intra_state=False,
        lines=[
            PdfLine(
                "Design", "998311", D("2.5"), "HRS", D("18000.00"),
                D("45000.00"), 1800, igst=D("8100.00"),
            )
        ],
        subtotal=D("45000.00"),
        igst=D("8100.00"),
        total=D("53100.00"),
    )


def main() -> int:
    pdf = render_pdf(sample())
    if pdf[:5] != b"%PDF-":
        print(f"NOT A PDF: {pdf[:40]!r}", file=sys.stderr)
        return 1
    if len(pdf) < 2000:
        print(f"SUSPICIOUSLY SMALL: {len(pdf)} bytes", file=sys.stderr)
        return 1
    print(f"rendered {len(pdf)} bytes")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
