# app/services/invoice_reminder_email.py
"""
The one email a dunning reminder sends, and the words it uses.

Written out here rather than in the sweep so the preview on the screen and the
message the customer receives are the same function. The tone escalates with the
step, and it never threatens: the person reading it is often an assistant who
cannot authorise a payment, and the thing that gets a bill paid is an amount, a
date, and a way to reply.

A payment link is included only when the workspace has connected a payment
provider. Without one there is nothing to link to, and a link to a page that says
"not switched on" is worse than asking them to reply, so the ask is to reply and
the invoice PDF is attached - the same reasoning as "one invoice per message".
"""

from app.core.errors import Refusal
import base64
import logging
from decimal import Decimal, ROUND_HALF_UP
from typing import Optional

from sqlalchemy.orm import Session

from app.models.finance import Invoice
from app.models.tenant import Tenant
from app.services.email_service import Emailer
from app.services.invoice_email import render_pdf, _document

logger = logging.getLogger(__name__)


#: The symbol a customer expects in front of an amount, by ISO code. Anything
#: not here is written with its code, which is honest rather than wrong.
SYMBOLS = {"INR": "₹", "USD": "$", "EUR": "€", "GBP": "£", "AED": "AED ", "SGD": "S$"}


def format_money(amount, currency: Optional[str]) -> str:
    """
    An amount the way a person reads one: grouped, two decimals, with its symbol.

    Indian grouping (12,34,567.00) is not western grouping (1,234,567.00) and a
    shop owner notices immediately which one they are being shown. The currency
    comes from the invoice, which is the document the customer keeps.
    """
    value = Decimal(str(amount or 0)).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
    sign = "-" if value < 0 else ""
    whole, _, cents = f"{abs(value):.2f}".partition(".")
    code = (currency or "").upper()

    if code == "INR" and len(whole) > 3:
        head, tail = whole[:-3], whole[-3:]
        groups = []
        while len(head) > 2:
            groups.insert(0, head[-2:])
            head = head[:-2]
        if head:
            groups.insert(0, head)
        grouped = ",".join(groups + [tail])
    else:
        grouped = f"{int(whole):,}" if whole.isdigit() else whole

    symbol = SYMBOLS.get(code)
    if symbol:
        return f"{sign}{symbol}{grouped}.{cents}"
    return f"{sign}{grouped}.{cents}" + (f" {code}" if code else "")


def _words(step: int, days_from_due: int, amount: str, number: str, due: str | None = None) -> dict:
    """
    The heading, the sentence and the ask, by step.

    The invoice number appears once in the body, in the sentence, and never again
    in a summary line under it: a reader who sees "INV/26/0001" twice starts
    wondering whether there are two invoices, which is the opposite of the point
    of sending one at a time.
    """
    when = f" on {due}" if due else ""
    if days_from_due < 0:
        return {
            "heading": f"Invoice {number} is due in {abs(days_from_due)} days",
            "lead": f"Invoice {number} for {amount} is due{when}.",
            "ask": "If it is already scheduled, thank you - you can ignore this.",
        }
    if step <= 1:
        return {
            "heading": f"Invoice {number} was due {days_from_due} days ago",
            "lead": f"Invoice {number} for {amount} was due{when} and is still open.",
            "ask": "Could you tell us when it is likely to be paid, or reply if something is wrong with it?",
        }
    if step <= 3:
        return {
            "heading": f"Invoice {number} is still unpaid",
            "lead": f"Invoice {number} for {amount} was due{when} and is now {days_from_due} days past that date.",
            "ask": "If it has already been paid, reply and we will check our side. Otherwise, please let us know the date.",
        }
    return {
        "heading": f"Invoice {number} needs attention",
        "lead": f"Invoice {number} for {amount} was due{when} and is now {days_from_due} days overdue.",
        "ask": "Please reply with a payment date, or tell us if there is a problem with the invoice. We would rather sort it out than keep writing.",
    }


def render_preview(db: Session, tenant_id: int, item) -> dict:
    """
    The subject and the body as the customer will read them.

    The preview on the screen exists so somebody can judge the email before it
    goes out, which only works if it is the email. So this is built from the same
    `_words` the sender uses, with the same formatted amount - not a summary of
    it, and not the raw numbers.
    """
    invoice: Invoice = item.invoice
    tenant: Optional[Tenant] = db.query(Tenant).filter(Tenant.id == tenant_id).first()
    number = invoice.invoice_number or str(invoice.id)
    amount = format_money(item.outstanding, invoice.currency)
    due = invoice.due_date.strftime("%d %b %Y") if invoice.due_date else None
    words = _words(item.step, item.days_from_due, amount, number, due)
    name = invoice.recipient_name or item.contact.name or "there"

    body = [
        f"Hello {name},",
        words["lead"],
        words["ask"],
        tenant.legal_name or tenant.name if tenant else "",
    ]
    return {
        "subject": words["heading"],
        "body": "\n".join(line for line in body if line),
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
        raise Refusal("That workspace no longer exists.")

    number = invoice.invoice_number or str(invoice.id)
    amount = format_money(item.outstanding, invoice.currency)
    due = invoice.due_date.strftime("%d %b %Y") if invoice.due_date else None
    words = _words(item.step, item.days_from_due, amount, number, due)

    pdf = render_pdf(_document(db, tenant, invoice))
    filename = f"{number.replace('/', '-')}.pdf"

    # Only a workspace that can take payment gets a link in the message. This is
    # also what keeps a billing email from being a marketing one: the link is the
    # workspace's own pay page, and nothing here composes promotional copy.
    from app.services import payments_provider

    pay_url = payments_provider.pay_url(invoice, tenant)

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
            "pay_url": pay_url,
        },
        attachments=[
            {"filename": filename, "content": base64.b64encode(pdf).decode("ascii")}
        ],
    )
    logger.info(
        "invoice reminder sent",
        extra={"invoice_id": invoice.id, "step": item.step, "to": item.to_email},
    )
