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
import json
import logging
from decimal import Decimal

from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi.responses import HTMLResponse, JSONResponse
from sqlalchemy.orm import Session

from app.database import get_identity_db
from app.models.tenant import Tenant
from app.services import payments_provider
from app.services.finance_service import FinanceService
from app.schemas.finance import PaymentCreate
from app.services.pay_link import PayLinkError, PayLinkRevoked, amount_due, describe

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


CHECKOUT_PAGE = """<!doctype html>
<html lang="en">
  <head>
    <meta charset="utf-8" />
    <meta name="viewport" content="width=device-width, initial-scale=1" />
    <title>Pay {business}</title>
    <style>
      body {{ margin: 0; background: #F7F7F7; font: 15px/1.5 -apple-system, "Segoe UI", Inter, sans-serif; color: #191A1C; }}
      main {{ max-width: 460px; margin: 12vh auto; background: #fff; border: 1px solid #E4E4E4; border-radius: 10px; padding: 28px; }}
      .note {{ color: #686C73; font-size: 13px; }}
    </style>
  </head>
  <body>
    <main>
      <h1 style="font-size:18px;margin:0 0 8px">Taking you to the payment page</h1>
      <p class="note">If nothing happens in a few seconds, this browser is blocking the payment
      page. Open this link in your usual browser and try again.</p>
    </main>
    <script src="https://checkout.razorpay.com/v1/checkout.js"></script>
    <script>
      var options = {payload};
      options.handler = function () {
        document.querySelector("h1").textContent = "Payment received";
        document.querySelector(".note").textContent =
          "Thank you. The invoice is marked paid as soon as the payment reaches the business, and you can close this page.";
      };
      new Razorpay(options).open();
    </script>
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
def pay_page(token: str, request: Request, db: Session = Depends(get_identity_db)):
    """
    What is owed, and what can be done about it.

    Every state is answered here rather than by a redirect: a customer who opens
    a link to an invoice that is already paid should be told so, not shown an
    error page or a second payment form.
    """
    try:
        invoice, due = describe(db, token)
    except PayLinkRevoked:
        return _page(
            "This payment link was cancelled",
            "The business cancelled this link, so it cannot be used to pay any more.",
            "Ask them to send a new link, or reply to the message you received.",
            status_code=410,
        )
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

    config = payments_provider.config_for(tenant)
    if config is None:
        return _page(
            f"{business}: invoice {number}",
            f"{due_text} is still due on invoice {number}.",
            "Online payment is not switched on for this business yet. Reply to the message you "
            "received and they will tell you how to pay.",
            extra=extra,
        )

    # The button posts rather than linking, so a link previewer that fetches this
    # page never starts a payment. The order is created on the post.
    # The action is the page's own path plus /start, built from the request. A
    # bare "start" resolves against the URL the browser is on, and the pay link
    # has no trailing slash: /v1/api/pay/<token> + "start" is /v1/api/pay/start,
    # which is not a route, so the button answered 405 in JSON. A customer's only
    # way to pay was broken by one missing path segment.
    pay_button = (
        f'<form method="post" action="{html.escape(request.url.path)}/start">'
        '<button type="submit" style="margin-top:16px;width:100%;padding:12px 16px;border:0;'
        'border-radius:8px;background:#191A1C;color:#fff;font:inherit;font-weight:600;cursor:pointer">'
        f"Pay {html.escape(due_text)}</button></form>"
    )
    return _page(
        f"{business}: invoice {number}",
        f"{due_text} is still due on invoice {number}.",
        "You will be taken to a secure payment page. The invoice is marked paid when the "
        "payment reaches the business, so you can close the page once you have paid.",
        extra=extra + pay_button,
    )


@router.post("/pay/{token}/start", response_class=HTMLResponse)
def start_payment(token: str, db: Session = Depends(get_identity_db)):
    """
    Create the provider's order and hand the customer to their checkout.

    Nothing is marked paid here. What comes back from the browser proves only
    that a browser came back, so the invoice is settled by the webhook below,
    which is signed.
    """
    try:
        invoice, due = describe(db, token)
    except PayLinkRevoked:
        return _page(
            "This payment link was cancelled",
            "The business cancelled this link, so it cannot be used to pay any more.",
            "Ask them to send a new link, or reply to the message you received.",
            status_code=410,
        )
    except PayLinkError:
        return _page(
            "This payment link is not valid",
            "We could not read this link.",
            "Ask the business to send the link again.",
            status_code=404,
        )

    tenant = db.query(Tenant).filter(Tenant.id == invoice.tenant_id).first()
    config = payments_provider.config_for(tenant)
    if config is None or due <= 0:
        # The link worked a moment ago and does not now (paid, or the provider was
        # disconnected). Sending them back to the page is the honest answer.
        return HTMLResponse(
            '<meta http-equiv="refresh" content="0;url=./" />', status_code=303
        )

    contact_name = invoice.recipient_name or ""
    try:
        order = payments_provider.create_order(
            config, invoice=invoice, amount=due, contact_name=contact_name
        )
    except payments_provider.ProviderNotConfigured as exc:
        return _page(
            "We could not start the payment",
            str(exc),
            # The reason above already says nothing was charged; repeating it here
            # read as two different reassurances for the same fact.
            "Reply to the message you received and the business will tell you how to pay.",
            status_code=503,
        )

    checkout = {
        "key": config.key_id,
        "order_id": order.get("id"),
        "amount": order.get("amount"),
        "currency": order.get("currency", "INR"),
        "name": (tenant.legal_name or tenant.name) if tenant else "Invoice",
        "description": f"Invoice {invoice.invoice_number or invoice.id}",
    }
    payload = json.dumps(checkout).replace("</", "<\\/")
    return HTMLResponse(
        CHECKOUT_PAGE.replace("{payload}", html.escape(payload)).replace(
            "{business}", html.escape(checkout["name"])
        )
    )


@router.post("/pay/{token}/webhook")
async def payment_webhook(token: str, request: Request, db: Session = Depends(get_identity_db)):
    """
    The provider telling us the money arrived.

    This is the only thing that marks an invoice paid. It answers 200 to anything
    it has correctly verified and does not act on, because a non-2xx makes the
    provider retry an event we already decided about; and it answers 400 to a bad
    signature, because that is not the provider.
    """
    try:
        invoice, _due = describe(db, token)
    except PayLinkError:
        raise HTTPException(status_code=404, detail="Unknown payment link.")

    tenant = db.query(Tenant).filter(Tenant.id == invoice.tenant_id).first()
    config = payments_provider.config_for(tenant)
    if config is None:
        raise HTTPException(status_code=404, detail="Unknown payment link.")

    body = await request.body()
    try:
        payments_provider.verify_webhook(
            config, body, request.headers.get("x-razorpay-signature")
        )
    except payments_provider.WebhookRejected as exc:
        logger.warning("payment webhook rejected", extra={"invoice_id": invoice.id, "why": str(exc)})
        raise HTTPException(status_code=400, detail="Bad signature.")

    try:
        payload = json.loads(body or b"{}")
    except ValueError:
        raise HTTPException(status_code=400, detail="Bad body.")

    capture = payments_provider.read_capture(payload)
    if capture is None:
        # Authorised, failed, refunded: acknowledged, not money.
        return JSONResponse({"status": "ignored"})

    remaining = amount_due(invoice)
    amount = capture.amount
    note = ""
    if amount > remaining:
        # The order was for what was owed at the time. If something else landed
        # in between, the invoice takes what it can and the excess is named in the
        # log for the workspace to refund - it is not silently dropped.
        note = (
            f"provider payment {capture.reference_id} was {amount}, "
            f"which is more than the {remaining} outstanding; recorded {remaining}"
        )
        logger.warning("payment exceeds outstanding balance", extra={
            "invoice_id": invoice.id, "paid": str(amount), "due": str(remaining),
            "provider_payment_id": capture.reference_id,
        })
        amount = remaining

    if amount <= 0:
        return JSONResponse({"status": "ignored"})

    FinanceService(db).process_payment(
        tenant_id=invoice.tenant_id,
        schema=PaymentCreate(
            invoice_id=invoice.id,
            amount=amount,
            method=payments_provider.RAZORPAY,
            reference_id=capture.reference_id if not note else f"{capture.reference_id}:due",
        ),
    )
    if note:
        from app.services.audit_service import AuditService

        AuditService(db).log_event(
            actor_id=None,
            entity="Invoice",
            entity_id=invoice.id,
            action="provider_payment_over_balance",
            changes={"note": {"old": None, "new": note}},
            tenant_id=invoice.tenant_id,
        )
        db.commit()
    return JSONResponse({"status": "recorded"})
