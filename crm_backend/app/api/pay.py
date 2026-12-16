# app/api/pay.py
"""
The public half of a pay link: what a customer sees when they open it.

No session, no password: the person opening this is the customer, not a user of
the product, and asking them to sign in before they can pay is how an invoice
goes unpaid. What protects it is the signed token (app/services/pay_link.py).

What the page says is decided by the invoice, not by the token: paid, cancelled,
overdue, or still owed. It shows the amount, the business it is owed to, and the
number the business gave it - and nothing about the person being billed, because
a pay link travels through mailboxes and forwarding.
"""

import html
import logging

from fastapi import APIRouter, Depends
from fastapi.responses import HTMLResponse
from sqlalchemy.orm import Session

from app.database import get_identity_db
from app.models.tenant import Tenant
from app.services.pay_link import PayLinkError, amount_due, describe

logger = logging.getLogger(__name__)

router = APIRouter()


PAGE = """<!doctype html>
<html lang="en">
  <head>
    <meta charset="utf-8" />
    <meta name="viewport" content="width=device-width, initial-scale=1" />
    <title>{title}</title>
    <style>
      body {{ margin: 0; background: #F7F7F7; font: 15px/1.5 -apple-system, "Segoe UI", Inter, sans-serif; color: #191A1C; }}
      main {{ max-width: 460px; margin: 10vh auto; background: #fff; border: 1px solid #E4E4E4; border-radius: 10px; padding: 28px 28px 24px; }}
      h1 {{ font-size: 18px; margin: 0 0 4px; }}
      .amount {{ font-size: 28px; font-weight: 600; margin: 14px 0 4px; }}
      p {{ margin: 0 0 10px; color: #4A4E55; }}
      .note {{ color: #686C73; font-size: 13px; }}
      dl {{ margin: 16px 0 0; display: grid; grid-template-columns: auto 1fr; gap: 6px 14px; font-size: 14px; }}
      dt {{ color: #686C73; }}
      dd {{ margin: 0; text-align: right; }}
    </style>
  </head>
  <body>
    <main>
      <h1>{heading}</h1>
      <p>{body}</p>
      {extra}
      <p class="note">{note}</p>
    </main>
  </body>
</html>
"""


def _page(heading: str, body: str, note: str, extra: str = "", status_code: int = 200) -> HTMLResponse:
    return HTMLResponse(
        PAGE.format(
            title=html.escape(heading),
            heading=html.escape(heading),
            body=html.escape(body),
            note=html.escape(note),
            extra=extra,
        ),
        status_code=status_code,
    )


def _money(amount, currency: str) -> str:
    code = (currency or "").upper()
    value = f"{amount:,.2f}"
    return f"{code} {value}".strip() if code else value


@router.get("/pay/{token}", response_class=HTMLResponse)
def pay_page(token: str, db: Session = Depends(get_identity_db)):
    """
    What is owed, and what can be done about it.

    Every state is answered here rather than by a redirect: a customer who opens
    a link to an invoice that is already paid should be told so, not shown an
    error page or a second payment form.
    """
    try:
        invoice, due = describe(db, token)
    except PayLinkError:
        return _page(
            "This payment link is not valid",
            "We could not read this link. It may have been shortened or edited by your mail client.",
            "Ask the business to send the link again, or reply to the message you received.",
            status_code=404,
        )

    tenant = db.query(Tenant).filter(Tenant.id == invoice.tenant_id).first()
    business = (tenant.legal_name or tenant.name) if tenant else "This business"
    number = invoice.document_number or f"#{invoice.id}"
    total = _money(invoice.total_amount, invoice.currency)
    due_text = _money(due, invoice.currency)

    if invoice.status == "cancelled":
        return _page(
            f"{business}: invoice cancelled",
            f"Invoice {number} for {total} was cancelled, so there is nothing to pay.",
            "If you think this is wrong, reply to the message you received from the business.",
        )

    if due <= 0 or invoice.status == "paid":
        return _page(
            f"{business}: invoice paid",
            f"Invoice {number} for {total} is paid in full. Thank you.",
            "Nothing further is needed. You can close this page.",
        )

    rows = [f"<dt>Invoice</dt><dd>{html.escape(number)}</dd>"]
    if invoice.due_date:
        rows.append(f"<dt>Due</dt><dd>{html.escape(invoice.due_date.strftime('%d %b %Y'))}</dd>")
    if due < invoice.total_amount:
        rows.append(f"<dt>Total</dt><dd>{html.escape(total)}</dd>")
        rows.append("<dt>Already paid</dt><dd>" + html.escape(_money(invoice.total_amount - due, invoice.currency)) + "</dd>")
    extra = "<dl>" + "".join(rows) + "</dl>"

    return _page(
        f"{business}: invoice {number}",
        f"{due_text} is still due on invoice {number}.",
        "Online payment is not switched on for this business yet. Reply to the message you "
        "received and they will tell you how to pay.",
        extra=extra,
    )
