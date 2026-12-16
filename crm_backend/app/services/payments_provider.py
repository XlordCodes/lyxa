# app/services/payments_provider.py
"""
Taking the money, behind one interface, with the workspace's own account.

What this owns:

- **The provider is the workspace's, not the platform's.** Keys live on the
  tenant, encrypted, the same way its Resend key does. A workspace that has not
  connected one cannot take online payment, and the pay page says so instead of
  offering a button that fails.
- **The webhook is the only thing that marks an invoice paid.** Not the browser
  coming back from checkout: a customer who closes the tab after paying must
  still be marked paid, and a customer who edits the return URL must not be.
- **A payment is recorded through FinanceService.process_payment**, whose
  `reference_id` idempotency is exactly what a provider's retry needs. There is
  no second payment path, and a replayed webhook is a no-op.
- **Signature verification happens here, with the workspace's webhook secret**,
  so the route never has to trust a body.
"""

import hashlib
import hmac
import logging
from dataclasses import dataclass
from decimal import Decimal, ROUND_HALF_UP
from typing import Optional

from sqlalchemy.orm import Session

from app.integrations import razorpay_client
from app.models.finance import Invoice
from app.models.tenant import Tenant

logger = logging.getLogger(__name__)

RAZORPAY = "razorpay"
SUPPORTED = (RAZORPAY,)


class ProviderNotConfigured(Exception):
    """This workspace cannot take online payment yet, with the reason to show."""


class WebhookRejected(Exception):
    """A webhook that did not come from the provider, or names nothing here."""


@dataclass
class ProviderConfig:
    provider: str
    key_id: str
    key_secret: str
    webhook_secret: Optional[str]


def config_for(tenant: Optional[Tenant]) -> Optional[ProviderConfig]:
    """The workspace's provider, or None when it has not connected one."""
    if tenant is None:
        return None
    provider = (tenant.payments_provider or "").strip().lower()
    if provider not in SUPPORTED:
        return None
    key_id = (tenant.payments_key_id or "").strip()
    key_secret = (tenant.payments_key_secret or "").strip()
    if not key_id or not key_secret:
        return None
    return ProviderConfig(
        provider=provider,
        key_id=key_id,
        key_secret=key_secret,
        webhook_secret=(tenant.payments_webhook_secret or "").strip() or None,
    )


def paise(amount: Decimal) -> int:
    """
    Rupees to paise, the way the amount was already rounded.

    Razorpay takes the smallest unit as an integer. Rounding again here would be
    a second opinion about the amount, so this only moves the decimal point.
    """
    return int((Decimal(amount) * 100).quantize(Decimal("1"), rounding=ROUND_HALF_UP))


def create_order(
    config: ProviderConfig, *, invoice: Invoice, amount: Decimal, contact_name: str
) -> dict:
    """
    An order for what is still owed on one invoice.

    The notes carry what the webhook will need to find its way back: the invoice
    and the workspace. They are not trusted on their own - the webhook's signature
    is - but they save a lookup by receipt string.
    """
    if config.provider != RAZORPAY:
        raise ProviderNotConfigured(f"{config.provider} is not supported yet.")

    receipt = f"inv-{invoice.id}"
    try:
        return razorpay_client.create_order(
            key_id=config.key_id,
            key_secret=config.key_secret,
            amount_paise=paise(amount),
            receipt=receipt,
            notes={
                "invoice_id": str(invoice.id),
                "tenant_id": str(invoice.tenant_id),
                "invoice_number": invoice.invoice_number or "",
                "customer": contact_name[:100],
            },
        )
    except razorpay_client.RazorpayError as exc:
        logger.warning(
            "payment order failed", extra={"invoice_id": invoice.id, "error": str(exc)}
        )
        raise ProviderNotConfigured(
            "The payment provider refused to start this payment. Nothing has been charged."
        ) from exc


def verify_webhook(config: ProviderConfig, body: bytes, signature: Optional[str]) -> None:
    """
    Whether this body came from Razorpay.

    Their scheme is an HMAC-SHA256 of the raw request body with the webhook
    secret the workspace set in their dashboard. The raw bytes matter: a body
    re-serialised from JSON is a different string and would never match.
    """
    if not config.webhook_secret:
        raise WebhookRejected("This workspace has no webhook secret set, so nothing can be trusted.")
    if not signature:
        raise WebhookRejected("No signature on the webhook.")
    expected = hmac.new(
        config.webhook_secret.encode(), body, hashlib.sha256
    ).hexdigest()
    if not hmac.compare_digest(expected, signature.strip()):
        raise WebhookRejected("The webhook signature does not match.")


@dataclass
class CapturedPayment:
    """What a webhook says was paid, in the terms this product records payments in."""

    reference_id: str
    amount: Decimal
    invoice_id: Optional[int]
    status: str
    method: str


def read_capture(payload: dict) -> Optional[CapturedPayment]:
    """
    The payment out of a webhook body, or None if this event is not a capture.

    Only `payment.captured` is money. `payment.authorized` is a hold,
    `payment.failed` is nothing, and treating either as paid is how a workspace
    ships goods against a payment that never settled.
    """
    event = payload.get("event")
    if event != "payment.captured":
        return None

    entity = ((payload.get("payload") or {}).get("payment") or {}).get("entity") or {}
    payment_id = entity.get("id")
    amount = entity.get("amount")
    if not payment_id or amount is None:
        return None

    notes = entity.get("notes") or {}
    invoice_id = notes.get("invoice_id")
    try:
        invoice_id_int = int(invoice_id) if invoice_id is not None else None
    except (TypeError, ValueError):
        invoice_id_int = None

    return CapturedPayment(
        reference_id=str(payment_id),
        # Razorpay reports paise; the ledger is in rupees.
        amount=(Decimal(str(amount)) / Decimal("100")).quantize(Decimal("0.01")),
        invoice_id=invoice_id_int,
        status=str(entity.get("status") or ""),
        method=str(entity.get("method") or "razorpay"),
    )


def invoice_for_webhook(db: Session, tenant_id: int, capture: CapturedPayment, token_invoice_id: int) -> Optional[Invoice]:
    """
    Which invoice this payment belongs to.

    The token in the webhook URL already names one, and that is the one used: a
    webhook body is the provider's, but the URL is the workspace's own link, and
    a payment cannot be attached to an invoice the link did not name.
    """
    return (
        db.query(Invoice)
        .filter(Invoice.id == token_invoice_id, Invoice.tenant_id == tenant_id)
        .first()
    )
