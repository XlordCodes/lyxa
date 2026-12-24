# app/api/payments.py
"""
Connecting the workspace's own payment provider, and getting a customer's link.

Three rules this route pair exists to hold:

- **A secret goes in and never comes back.** The key secret and the webhook
  secret are write-only: they are stored encrypted, and every read answers only
  the key id and whether a secret is set. A response that echoes a secret would
  end up in a log, a screenshot or a support thread.
- **The screen can be honest with nothing in it.** Reading this route on a
  workspace that has connected nothing answers `connected: false` plus the
  webhook URL to paste into Razorpay, so the screen can say what is missing and
  where to get it instead of showing an empty form with no explanation.
- **The link only exists when the workspace can take payment.** Asking for an
  invoice's pay link on a workspace with no provider is a 409 with the reason,
  not a URL to a page that says the business has not switched it on.
"""

import logging
from typing import Optional

from fastapi import APIRouter, Depends, HTTPException, status
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from app.core.config import settings
from app.core.permissions import require_member
from app.database import get_db
from app.models.auth import User
from app.models.finance import Invoice
from app.models.tenant import Tenant
from app.services import pay_link, payments_provider
from app.services.audit_service import AuditService

logger = logging.getLogger(__name__)

router = APIRouter()

PROVIDER = payments_provider.RAZORPAY


class ProviderOut(BaseModel):
    """Everything the screen may know. There is no field for a secret."""

    provider: str
    key_id: Optional[str] = None
    #: True only when both halves are stored: a key id with no secret cannot
    #: take a payment, so it is not connected.
    connected: bool = False
    key_secret_set: bool = False
    webhook_secret_set: bool = False
    #: The URL the workspace pastes into its Razorpay dashboard.
    webhook_url: str


class ProviderIn(BaseModel):
    key_id: str = Field(..., min_length=4, max_length=120)
    #: Optional on update: a workspace changing only its webhook secret must not
    #: have to paste the key secret again.
    key_secret: Optional[str] = Field(None, min_length=4, max_length=200)
    webhook_secret: Optional[str] = Field(None, min_length=4, max_length=200)


class PayLinkOut(BaseModel):
    url: str


def _tenant(db: Session, tenant_id: int) -> Tenant:
    tenant = db.query(Tenant).filter(Tenant.id == tenant_id).first()
    if tenant is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Workspace not found")
    return tenant


def _webhook_url() -> str:
    base = (settings.PUBLIC_BASE_URL or "").rstrip("/")
    return f"{base}/v1/api/pay/{{token}}/webhook"


def _out(tenant: Tenant) -> ProviderOut:
    config = payments_provider.config_for(tenant)
    return ProviderOut(
        provider=PROVIDER,
        key_id=tenant.payments_key_id or None,
        connected=config is not None,
        key_secret_set=bool((tenant.payments_key_secret or "").strip()),
        webhook_secret_set=bool((tenant.payments_webhook_secret or "").strip()),
        webhook_url=_webhook_url(),
    )


@router.get("/finance/payments-provider", response_model=ProviderOut)
def read_provider(
    db: Session = Depends(get_db),
    current_user: User = Depends(require_member()),
):
    """Which payment provider this workspace has connected, without its secrets."""
    return _out(_tenant(db, current_user.tenant_id))


@router.put("/finance/payments-provider", response_model=ProviderOut)
def connect_provider(
    payload: ProviderIn,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_member()),
):
    """
    Store the workspace's Razorpay credentials.

    The audit row records which fields changed and nothing else: a change log
    that quotes a key secret is a second copy of the secret, in a table nobody
    thought of as secret.
    """
    tenant = _tenant(db, current_user.tenant_id)

    if not payload.key_secret and not (tenant.payments_key_secret or "").strip():
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="A key secret is needed as well as the key id: Razorpay shows both together.",
        )

    changed = ["key_id"]
    tenant.payments_provider = PROVIDER
    tenant.payments_key_id = payload.key_id.strip()
    if payload.key_secret:
        tenant.payments_key_secret = payload.key_secret.strip()
        changed.append("key_secret")
    if payload.webhook_secret:
        tenant.payments_webhook_secret = payload.webhook_secret.strip()
        changed.append("webhook_secret")

    AuditService(db).log_event(
        actor_id=current_user.id,
        entity="Tenant",
        entity_id=tenant.id,
        action="payments_provider_connected",
        changes={name: {"old": None, "new": "set"} for name in changed},
        tenant_id=current_user.tenant_id,
    )
    db.commit()
    db.refresh(tenant)
    logger.info(
        "payments provider connected",
        extra={"tenant_id": tenant.id, "fields": changed},
    )
    return _out(tenant)


@router.delete("/finance/payments-provider", response_model=ProviderOut)
def disconnect_provider(
    db: Session = Depends(get_db),
    current_user: User = Depends(require_member()),
):
    """
    Forget the workspace's provider, and say so in the audit trail.

    Every link already sent stops being payable, which is the point: a workspace
    that disconnects its provider has decided it is not taking online payment,
    and an old link that still takes money would be the opposite.
    """
    tenant = _tenant(db, current_user.tenant_id)
    had = payments_provider.config_for(tenant) is not None

    tenant.payments_provider = None
    tenant.payments_key_id = None
    tenant.payments_key_secret = None
    tenant.payments_webhook_secret = None

    AuditService(db).log_event(
        actor_id=current_user.id,
        entity="Tenant",
        entity_id=tenant.id,
        action="payments_provider_disconnected",
        changes={"connected": {"old": had, "new": False}},
        tenant_id=current_user.tenant_id,
    )
    db.commit()
    db.refresh(tenant)
    logger.info("payments provider disconnected", extra={"tenant_id": tenant.id})
    return _out(tenant)


@router.post("/finance/invoices/{invoice_id}/pay-link/revoke", response_model=PayLinkOut)
def revoke_invoice_pay_link(
    invoice_id: int,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_member()),
):
    """
    Call back every pay link sent for this invoice, and hand back the new one.

    The link is a signed token, not a row, so there is nothing to delete: the
    invoice keeps a version number, the token carries it, and incrementing the
    number is what makes every link already in somebody's inbox stop working.
    The new link is returned in the same answer, because a business cancelling a
    link almost always needs the replacement - sending one to the right address
    is the usual reason for cancelling the one sent to the wrong one.

    What this refuses, and why each refusal is a sentence rather than a silent
    success: an invoice that is already paid has no link worth cancelling, and
    telling somebody their link was cancelled when the money has arrived would
    invite them to chase a customer who has already paid.
    """
    invoice = (
        db.query(Invoice)
        .filter(Invoice.id == invoice_id, Invoice.tenant_id == current_user.tenant_id)
        .first()
    )
    if invoice is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Invoice not found")

    tenant = _tenant(db, current_user.tenant_id)
    if payments_provider.config_for(tenant) is None:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=(
                "This workspace has not connected a payment provider, so there are no pay "
                "links to cancel. Connect Razorpay in Settings first."
            ),
        )
    if invoice.status == "paid":
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="This invoice is already paid, so there is no pay link to cancel.",
        )
    if invoice.status == "cancelled":
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="This invoice was cancelled, so there is no pay link to cancel.",
        )

    old_version = int(invoice.pay_link_version or 0)
    invoice.pay_link_version = old_version + 1
    AuditService(db).log_event(
        actor_id=current_user.id,
        entity="Invoice",
        entity_id=invoice.id,
        action="pay_link_revoked",
        changes={"pay_link_version": {"old": old_version, "new": invoice.pay_link_version}},
        tenant_id=current_user.tenant_id,
    )
    db.commit()
    db.refresh(invoice)
    logger.info(
        "pay link revoked",
        extra={"tenant_id": tenant.id, "invoice_id": invoice.id, "version": invoice.pay_link_version},
    )
    return PayLinkOut(url=payments_provider.pay_url(invoice, tenant))


@router.get("/finance/invoices/{invoice_id}/pay-link", response_model=PayLinkOut)
def invoice_pay_link(
    invoice_id: int,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_member()),
):
    """
    A payment link for one invoice.

    A workspace with no provider connected gets a 409 that says to connect one,
    rather than a link that would not take a payment.
    """
    invoice = (
        db.query(Invoice)
        .filter(Invoice.id == invoice_id, Invoice.tenant_id == current_user.tenant_id)
        .first()
    )
    if invoice is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Invoice not found")

    tenant = _tenant(db, current_user.tenant_id)
    url = payments_provider.pay_url(invoice, tenant)
    if url is None:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=(
                "This workspace has not connected a payment provider yet, so there is no "
                "pay link to send. Connect Razorpay in Settings first."
            ),
        )
    return PayLinkOut(url=url)
