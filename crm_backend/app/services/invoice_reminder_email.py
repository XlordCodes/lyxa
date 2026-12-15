# app/services/invoice_reminder_email.py
"""
The one email a dunning reminder sends, and the words it uses.

Written out here rather than in the sweep so the preview on the screen and the
message the customer receives are the same function. The tone escalates with the
step, and it never threatens: the person reading it is often an assistant who
cannot authorise a payment, and the thing that gets a bill paid is an amount, a
date, and a way to reply.

No payment link is included because this product does not take card payments
online. The ask is to reply, and the invoice PDF is attached so the email is
self-contained - the same reasoning as "one invoice per message".
"""

import base64
import logging
from typing import Optional

from sqlalchemy.orm import Session

from app.models.finance import Invoice
from app.models.tenant import Tenant
from app.services.email_service import Emailer
from app.services.invoice_email import render_pdf, _document

logger = logging.getLogger(__name__)


def _words(step: int, days_from_due: int, amount: str, number: str) -> dict:
    """The heading, the sentence and the ask, by step."""
    if days_from_due < 0:
        return {
            "heading": f"Invoice {number} is due in {abs(days_from_due)} days",
            "lead": f"A reminder that invoice {number} is due soon.",
            "ask": "If it is already scheduled, thank you - you can ignore this.",
        }
    if step <= 1:
        return {
            "heading": f"Invoice {number} was due {days_from_due} days ago",
            "lead": f"Invoice {number} has passed its due date and is still open.",
            "ask": "Could you tell us when it is likely to be paid, or reply if something is wrong with it?",
        }
    if step <= 3:
        return {
            "heading": f"Invoice {number} is still unpaid",
            "lead": f"Invoice {number} is now {days_from_due} days past its due date.",
            "ask": "If it has already been paid, reply and we will check our side. Otherwise, please let us know the date.",
        }
    return {
        "heading": f"Invoice {number} needs attention",
        "lead": f"Invoice {number} is {days_from_due} days past its due date and is still unpaid.",
        "ask": "Please reply with a payment date, or tell us if there is a problem with the invoice. We would rather sort it out than keep writing.",
    }


def send_reminder(db: Session, tenant_id: int, item) -> None:
    """
    Send one reminder about one invoice.

    Raises whatever the mailer raises: the caller records the failure against the
    invoice, so a workspace can see that the reminder did not go rather than
    believing it did.
    """
    invoice: Invoice = item.invoice
    tenant: Optional[Tenant] = db.query(Tenant).filter(Tenant.id == tenant_id).first()
    if tenant is None:
        raise ValueError("That workspace no longer exists.")

    number = invoice.invoice_number or str(invoice.id)
    amount = f"{item.outstanding} {invoice.currency or ''}".strip()
    words = _words(item.step, item.days_from_due, amount, number)

    pdf = render_pdf(_document(db, tenant, invoice))
    filename = f"{number.replace('/', '-')}.pdf"

    Emailer().send_mail(
        db=db,
        tenant_id=tenant_id,
        to_email=item.to_email,
        subject=words["heading"],
        template_name="invoice_reminder",
        context={
            **words,
            "name": invoice.recipient_name or item.contact.name or "",
            "amount_due": amount,
            "invoice_number": number,
            "due_date": invoice.due_date.strftime("%d %b %Y") if invoice.due_date else None,
            "workspace": tenant.legal_name or tenant.name,
        },
        attachments=[
            {"filename": filename, "content": base64.b64encode(pdf).decode("ascii")}
        ],
    )
    logger.info(
        "invoice reminder sent",
        extra={"invoice_id": invoice.id, "step": item.step, "to": item.to_email},
    )
