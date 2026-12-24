# app/services/invoice_pdf.py
"""
An issued invoice as a PDF, which is the file a buyer actually keeps.

The print view and this renderer have to say the same thing, and the honest way
to keep them in step is to keep the content in one place per language and the
test in another: `tests/integration/test_invoice_pdf.py` renders an invoice and
checks the text, and the print view is checked by looking at it.

Why WeasyPrint rather than a browser: no Chromium download, no second process to
supervise, and the layout stays HTML and CSS, which is the same shape as the
screen it mirrors. The cost is the system libraries, which the deploy image now
carries and a CI job proves by rendering inside that image.

Rule 46 decides what is on the page, so the order below is the rule's rather
than a designer's: supplier, serial and date, recipient, the line table with
CGST and SGST or IGST in separate columns, the place of supply, the
reverse-charge line, and the signature.
"""

import html
from dataclasses import dataclass, field
from decimal import Decimal
from typing import List, Optional

from app.services.gst_states import STATE_NAMES


def _money(value: Optional[Decimal]) -> str:
    amount = Decimal(str(value or 0))
    whole, _, paise = f"{amount:.2f}".partition(".")
    # Indian grouping: 12,34,567.89 rather than 1,234,567.89.
    sign = "-" if whole.startswith("-") else ""
    digits = whole.lstrip("-")
    if len(digits) > 3:
        head, tail = digits[:-3], digits[-3:]
        groups = []
        while len(head) > 2:
            groups.insert(0, head[-2:])
            head = head[:-2]
        if head:
            groups.insert(0, head)
        digits = ",".join(groups + [tail])
    return f"{sign}{digits}.{paise}"


def _quantity(value: Optional[Decimal]) -> str:
    amount = Decimal(str(value or 0))
    text = f"{amount.normalize():f}"
    return text.rstrip("0").rstrip(".") if "." in text else text


def _rate(bp: Optional[int]) -> str:
    if bp is None:
        return ""
    return f"@{(Decimal(bp) / Decimal(100)).normalize():f}%"


@dataclass
class PdfLine:
    description: str
    hsn_sac: Optional[str]
    quantity: Decimal
    unit: Optional[str]
    unit_price: Decimal
    taxable_value: Decimal
    tax_rate_bp: Optional[int]
    cgst: Decimal = Decimal("0")
    sgst: Decimal = Decimal("0")
    igst: Decimal = Decimal("0")


@dataclass
class PdfInvoice:
    """Everything the page needs, taken off the row rather than joined live."""

    number: str
    issued_on: str
    supplier_name: str
    supplier_address: str
    supplier_gstin: Optional[str]
    recipient_name: str
    recipient_address: Optional[str]
    recipient_gstin: Optional[str]
    place_of_supply: str
    reverse_charge: bool
    intra_state: bool
    lines: List[PdfLine] = field(default_factory=list)
    subtotal: Decimal = Decimal("0")
    cgst: Decimal = Decimal("0")
    sgst: Decimal = Decimal("0")
    igst: Decimal = Decimal("0")
    total: Decimal = Decimal("0")
    #: The payment term, printed on the document the buyer receives. Not
    #: decoration: it is the sentence that says when the money is due.
    payment_terms: str = "Payable on receipt."
    cancelled_note: Optional[str] = None


CSS = """
@page { size: A4; margin: 18mm 16mm; }
body { font-family: 'DejaVu Sans', sans-serif; font-size: 10pt; color: #1b1b1b; }
h1 { font-size: 13pt; margin: 0; }
.muted { color: #6b6b6b; }
.right { text-align: right; }
table { width: 100%; border-collapse: collapse; }
th { text-align: left; font-weight: 600; color: #6b6b6b; font-size: 8.5pt;
     border-bottom: 0.6pt solid #d8d8d8; padding: 5pt 0; }
td { padding: 5pt 0; border-bottom: 0.4pt solid #ededed; vertical-align: top; }
.totals td { border: none; padding: 2pt 0; }
.head { display: flex; justify-content: space-between; }
.rule { border-top: 0.6pt solid #d8d8d8; margin: 10pt 0; }
.small { font-size: 8pt; }
.sign { margin-top: 26pt; }
"""


def _escape(value: Optional[str]) -> str:
    return html.escape(value or "")


def render_html(invoice: PdfInvoice) -> str:
    """
    The invoice as the HTML the PDF is printed from.

    The tax columns follow the supply: CGST and SGST for a supply inside the
    state, IGST for one across states, which is what the invoice's own
    intra_state flag decides.
    """
    tax_headers = (
        "<th class='right'>CGST</th><th class='right'>SGST</th>"
        if invoice.intra_state
        else "<th class='right'>IGST</th>"
    )
    rows = []
    for line in invoice.lines:
        tax_cells = (
            f"<td class='right'>{_money(line.cgst)}</td><td class='right'>{_money(line.sgst)}</td>"
            if invoice.intra_state
            else f"<td class='right'>{_money(line.igst)}</td>"
        )
        rows.append(
            "<tr>"
            f"<td>{_escape(line.description)}</td>"
            f"<td class='muted'>{_escape(line.hsn_sac)}</td>"
            f"<td class='right muted'>{_quantity(line.quantity)} {_escape(line.unit)}</td>"
            f"<td class='right muted'>{_money(line.unit_price)}<br><span class='small'>{_rate(line.tax_rate_bp)}</span></td>"
            f"<td class='right'>{_money(line.taxable_value)}</td>"
            f"{tax_cells}"
            "</tr>"
        )

    tax_total_rows = (
        f"<tr><td class='right muted'>CGST</td><td class='right'>{_money(invoice.cgst)}</td></tr>"
        f"<tr><td class='right muted'>SGST</td><td class='right'>{_money(invoice.sgst)}</td></tr>"
        if invoice.intra_state
        else f"<tr><td class='right muted'>IGST</td><td class='right'>{_money(invoice.igst)}</td></tr>"
    )

    cancelled = (
        f"<p class='small muted'>{_escape(invoice.cancelled_note)}</p>"
        if invoice.cancelled_note
        else ""
    )

    return f"""<!doctype html>
<html><head><meta charset="utf-8"><style>{CSS}</style></head>
<body>
  <div class="head">
    <div>
      <h1>{_escape(invoice.supplier_name)}</h1>
      <p class="small muted">{_escape(invoice.supplier_address)}</p>
      <p class="small muted">{'GSTIN ' + _escape(invoice.supplier_gstin) if invoice.supplier_gstin else ''}</p>
    </div>
    <div class="right">
      <p class="small muted">TAX INVOICE</p>
      <h1>{_escape(invoice.number)}</h1>
      <p class="small muted">{_escape(invoice.issued_on)}</p>
    </div>
  </div>
  <div class="rule"></div>
  <table>
    <tr>
      <td style="width:50%">
        <p class="small muted">BILLED TO</p>
        <p>{_escape(invoice.recipient_name)}</p>
        <p class="small muted">{_escape(invoice.recipient_address)}</p>
        <p class="small muted">{'GSTIN ' + _escape(invoice.recipient_gstin) if invoice.recipient_gstin else 'Unregistered'}</p>
      </td>
      <td style="width:50%">
        <p class="small muted">PLACE OF SUPPLY</p>
        <p>{_escape(invoice.place_of_supply)}</p>
        <p class="small muted">Reverse charge: {'Yes' if invoice.reverse_charge else 'No'}</p>
      </td>
    </tr>
  </table>
  <table style="margin-top:14pt">
    <thead><tr>
      <th>Description</th><th>HSN/SAC</th><th class="right">Qty</th>
      <th class="right">Rate</th><th class="right">Taxable</th>{tax_headers}
    </tr></thead>
    <tbody>{''.join(rows)}</tbody>
  </table>
  <table class="totals" style="width:55%; margin-left:45%; margin-top:8pt">
    <tr><td class="right muted">Taxable value</td><td class="right">{_money(invoice.subtotal)}</td></tr>
    {tax_total_rows}
    <tr><td class="right" style="font-weight:600; border-top:0.6pt solid #d8d8d8">Total</td>
        <td class="right" style="font-weight:600; border-top:0.6pt solid #d8d8d8">{_money(invoice.total)}</td></tr>
  </table>
  <p class="small muted right">All amounts in INR.</p>
  {cancelled}
  <div class="sign">
    <table><tr>
      <td class="small muted" style="border:none">{_escape(invoice.payment_terms)}</td>
      <td class="right" style="border:none">
        <p class="small muted">For {_escape(invoice.supplier_name)}</p>
        <p class="small muted" style="margin-top:22pt">Authorised signatory</p>
      </td>
    </tr></table>
  </div>
</body></html>"""


def render_pdf(invoice: PdfInvoice) -> bytes:
    """The bytes of the PDF. Imported lazily so the app boots without the libs."""
    from weasyprint import HTML

    return HTML(string=render_html(invoice)).write_pdf()


def place_of_supply_name(code: Optional[str]) -> str:
    """The state's name for a GST state code, or the code itself when it is not one we know."""
    if not code:
        return ""
    return STATE_NAMES.get(code, code)
