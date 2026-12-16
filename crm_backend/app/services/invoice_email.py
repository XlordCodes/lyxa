# app/services/invoice_email.py
"""
Emailing an invoice we issued, with the invoice as a PDF.

The send path already existed for invoices somebody else issued: it uploads the
attached file to WhatsApp. An issued invoice has no file, which is why the one
kind of invoice this product makes itself was the one it could not send.

So the PDF is rendered here, at send time, from the row. Rendering at send time
rather than storing a copy means the file always matches the invoice: a document
stored at issue would go stale the moment the row changed, and a stale invoice in
a buyer's inbox is a worse problem than a slow send.
"""

import base64
import logging
from typing import Optional

from sqlalchemy.orm import Session

from app.models.crm import Contact
from app.models.finance import Invoice
from app.models.tenant import Tenant
from app.services import payments_provider
from app.services.email_service import Emailer, EmailSuppressed
from app.services.invoice_pdf import (
    PdfInvoice,
    PdfLine,
    _money,
    place_of_supply_name,
    render_pdf,
)

logger = logging.getLogger(__name__)


class InvoiceEmailRefused(ValueError):
    """The invoice cannot be emailed, and the sentence says what to fix."""


class InvoiceNotFound(LookupError):
    """
    No such invoice in this workspace.

    Separate from the refusals because it has to answer 404: an invoice that
    belongs to another workspace must be indistinguishable from one that does
    not exist, or the endpoint becomes a way to learn which ids are real.
    """


def _document(db: Session, tenant: Tenant, invoice: Invoice) -> PdfInvoice:
    lines = [
        PdfLine(
            description=item.description,
            hsn_sac=item.hsn_sac,
            quantity=item.quantity,
            unit=item.unit,
            unit_price=item.unit_price,
            taxable_value=item.taxable_value,
            tax_rate_bp=item.tax_rate_bp,
            cgst=item.cgst_amount or 0,
            sgst=item.sgst_amount or 0,
            igst=item.igst_amount or 0,
        )
        for item in invoice.items
    ]
    address = ", ".join(
        part
        for part in (
            tenant.address_line1,
            tenant.address_line2,
            tenant.city,
            tenant.postal_code,
        )
        if part
    )
    issued_on = invoice.issued_at.strftime("%d %b %Y") if invoice.issued_at else ""
    return PdfInvoice(
        number=invoice.invoice_number or "",
        issued_on=issued_on,
        # The identity this invoice was issued under. The workspace is the
        # fallback only for a row that predates the snapshot.
        supplier_name=invoice.issuer_name or tenant.legal_name or tenant.name,
        supplier_address=invoice.issuer_address or address,
        supplier_gstin=invoice.issuer_gstin or tenant.gstin,
        recipient_name=invoice.recipient_name or "",
        recipient_address=invoice.recipient_address,
        recipient_gstin=invoice.recipient_gstin,
        place_of_supply=place_of_supply_name(invoice.place_of_supply_state_code),
        reverse_charge=bool(invoice.reverse_charge),
        intra_state=invoice.tax_treatment == "intra_state",
        lines=lines,
        subtotal=invoice.subtotal or 0,
        cgst=sum((line.cgst for line in lines), start=0),
        sgst=sum((line.sgst for line in lines), start=0),
        igst=sum((line.igst for line in lines), start=0),
        total=invoice.total_amount,
        payment_terms=(
            f"Payable by {invoice.due_date.strftime('%d %b %Y')}."
            if invoice.due_date
            else "Payable on receipt."
        ),
        cancelled_note=(
            f"Cancelled: {invoice.void_reason}." if invoice.cancelled_at and invoice.void_reason else None
        ),
    )


def default_caption(invoice: Invoice) -> str:
    """
    The one line a buyer needs before opening the file.

    "Invoice INV/2026-27/0008 - 61,388.00, due 5 Dec 2026". An empty caption
    leaves the customer to open a PDF to find out what it is for and when it is
    due, and a chat is where they will read it first.
    """
    parts = [f"Invoice {invoice.invoice_number}"]
    if invoice.total_amount is not None:
        parts[0] = f"{parts[0]} - {_money(invoice.total_amount)}"
    if invoice.due_date is not None:
        parts.append(f"due {invoice.due_date.strftime('%-d %b %Y')}")
    return ", ".join(parts)


def render_for_customer(db: Session, tenant_id: int, invoice: Invoice) -> tuple[bytes, str]:
    """
    The invoice as a PDF and the filename to send it under.

    The same renderer the email path uses, exposed because WhatsApp needs the
    bytes rather than an attachment. Refused, with a sentence, when the invoice
    is not one this workspace issued (there is no PDF to render) or is voided: a
    cancelled invoice must not reach the customer as if it were owed.
    """
    if invoice.invoice_number is None:
        raise InvoiceEmailRefused(
            "That invoice has no document attached and no serial of its own, so there is "
            "nothing to send. Attach the document your accounting tool issued, or issue the "
            "invoice from here first."
        )
    if invoice.cancelled_at is not None:
        raise InvoiceEmailRefused(
            f"Invoice {invoice.invoice_number} is voided. A cancelled invoice is not sent "
            "to the customer as if it were owed."
        )
    tenant = db.query(Tenant).filter(Tenant.id == tenant_id).first()
    if tenant is None:
        raise InvoiceEmailRefused("That workspace no longer exists.")
    pdf = render_pdf(_document(db, tenant, invoice))
    return pdf, f"{(invoice.invoice_number or 'invoice').replace('/', '-')}.pdf"


def send(
    db: Session,
    tenant_id: int,
    invoice_id: int,
    *,
    to_email: Optional[str] = None,
) -> str:
    """
    Email one issued invoice with its PDF attached, and return the address used.

    Refused, with a sentence, when the invoice is not one we issued (there is no
    PDF to render), when it is cancelled (a voided document must not be sent as
    if it were owed), or when there is no address to send it to.
    """
    invoice = (
        db.query(Invoice)
        .filter(Invoice.id == invoice_id, Invoice.tenant_id == tenant_id)
        .first()
    )
    if invoice is None:
        raise InvoiceNotFound("Invoice not found.")
    if invoice.invoice_number is None:
        raise InvoiceEmailRefused(
            "That invoice carries a document your accounting tool issued, so send that "
            "document instead. This path renders the PDF for invoices this workspace issued."
        )
    if invoice.cancelled_at is not None:
        raise InvoiceEmailRefused(
            f"Invoice {invoice.invoice_number} is voided. A cancelled invoice is not sent "
            "to the customer as if it were owed."
        )

    tenant = db.query(Tenant).filter(Tenant.id == tenant_id).first()
    if tenant is None:
        raise InvoiceEmailRefused("That workspace no longer exists.")

    contact = db.query(Contact).filter(Contact.id == invoice.contact_id).first()
    recipient = (to_email or (contact.email if contact else None) or "").strip()
    if not recipient:
        raise InvoiceEmailRefused(
            f"{invoice.recipient_name or 'This customer'} has no email address on record."
        )

    pdf = render_pdf(_document(db, tenant, invoice))
    filename = f"{(invoice.invoice_number or 'invoice').replace('/', '-')}.pdf"

    Emailer().send_mail(
        db=db,
        tenant_id=tenant_id,
        to_email=recipient,
        subject=f"Invoice {invoice.invoice_number} from {tenant.legal_name or tenant.name}",
        template_name="invoice_email",
        context={
            "name": invoice.recipient_name or (contact.name if contact else ""),
            "amount_due": f"{invoice.total_amount}",
            "due_date": invoice.due_date.strftime("%d %b %Y") if invoice.due_date else "On receipt",
            # Present only when the workspace has connected a payment provider:
            # the template shows a button when it is there and says nothing when
            # it is not.
            "pay_url": payments_provider.pay_url(invoice, tenant),
        },
        attachments=[
            {
                "filename": filename,
                "content": base64.b64encode(pdf).decode("ascii"),
            }
        ],
    )

    logger.info(
        "invoice emailed",
        extra={"invoice_id": invoice.id, "tenant_id": tenant_id, "number": invoice.invoice_number},
    )
    return recipient
