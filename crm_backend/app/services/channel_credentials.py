# app/services/channel_credentials.py
"""
Module: Channel Credentials
Context: Pod C - Integrations (BYON).

Resolves the credentials an outbound send should use.

Every tenant may bring its own WhatsApp Cloud API number and its own Resend
key. Both helpers take the tenant id explicitly and never read the request
context, so the same call works from a route and from a Celery worker.

The two channels differ on purpose:

- WhatsApp has no platform fallback. A message must leave from the number the
  tenant registered, or it arrives from an identity the recipient does not
  recognise. A tenant with no number configured gets an error, not a send.
- Email falls back to ``settings.RESEND_API_KEY``. ``Tenant.resend_api_key`` is
  documented as optional and ``.env.example`` promises the global key is used
  when a tenant has not set one.

Both are the single place a caller learns which credential to use. Callers pass
the result to the client; nothing reads these values out of module globals.
"""

from typing import NamedTuple, Optional

from sqlalchemy.orm import Session

from app.core.config import settings
from app.models.tenant import Tenant


class CredentialsNotConfigured(Exception):
    """The tenant has no usable credentials for this channel."""


class WhatsAppCredentials(NamedTuple):
    phone_number_id: str
    access_token: str


def _tenant(db: Session, tenant_id: Optional[int]) -> Optional[Tenant]:
    if tenant_id is None:
        return None
    return db.query(Tenant).filter(Tenant.id == tenant_id).first()


def whatsapp_credentials(db: Session, tenant_id: Optional[int]) -> WhatsAppCredentials:
    """
    Return the tenant's own number and token.

    Raises CredentialsNotConfigured rather than falling back to the platform
    number, so a misconfigured workspace fails visibly instead of sending from
    someone else's identity.
    """
    tenant = _tenant(db, tenant_id)
    phone_number_id = tenant.wa_phone_number_id if tenant else None
    # wa_access_token is a property: it decrypts the stored Fernet token.
    access_token = tenant.wa_access_token if tenant else None

    if not phone_number_id or not access_token:
        raise CredentialsNotConfigured(
            f"Tenant {tenant_id} has no WhatsApp credentials configured. "
            "Set wa_phone_number_id and wa_access_token in workspace settings."
        )

    return WhatsAppCredentials(phone_number_id=phone_number_id, access_token=access_token)


def resend_api_key(db: Session, tenant_id: Optional[int]) -> Optional[str]:
    """Return the tenant's Resend key, falling back to the platform key."""
    tenant = _tenant(db, tenant_id)
    tenant_key = tenant.resend_api_key if tenant else None
    return tenant_key or settings.RESEND_API_KEY
