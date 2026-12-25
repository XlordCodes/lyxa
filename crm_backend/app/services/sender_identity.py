"""
Which identity an email leaves as.

Resend's own multi-tenant guidance is the reason this is not a constant:

- A single account shares one sending reputation across everything it sends, so
  one tenant's list can damage another tenant's deliverability. A workspace that
  brings its own key sends on its own reputation; the platform key's reputation
  is shared by every workspace on it.
- An account's plan caps how many sending domains it can host. That cap is what
  limits how many workspaces one platform account can serve on their own domain,
  so "bring your own key" is not only a preference, it is the scaling path.

The identity itself: a workspace with its own key sends as itself, and a
workspace on the platform key sends from a per-workspace local part on the
platform's dedicated sending subdomain. Never the bare domain: mail from an apex
carries the whole domain's reputation, and its SPF and DKIM records are the ones
that also carry real mail.
"""

import re
from enum import Enum
from typing import NamedTuple, Optional

from sqlalchemy.orm import Session

from app.core.config import settings
from app.models.tenant import Tenant

# A sending domain must be a subdomain (three labels or more), so the platform
# never sends from an apex. See PLATFORM_SENDING_DOMAIN.
MIN_PLATFORM_DOMAIN_LABELS = 3

_SAFE_NAME = re.compile(r"^[A-Za-z0-9 .,&'()+-]+$")
_SLUG_STRIP = re.compile(r"[^a-z0-9]+")


class SendingMode(str, Enum):
    """Which of the two identities a workspace sends as."""

    OWN_DOMAIN = "own_domain"
    PLATFORM = "platform"


class SenderIdentity(NamedTuple):
    header: str  # exactly what goes in the From field
    address: str
    name: str
    mode: SendingMode


class SenderIdentityNotConfigured(Exception):
    """The workspace cannot send until something about its identity is set."""


#: A bare hostname and nothing else: dot-separated labels of letters, digits and
#: hyphens, no leading or trailing hyphen in a label, no scheme, no port, no path,
#: no trailing dot, no whitespace. Written as a pattern rather than by counting
#: labels, because "https://send.example.com" has three labels and is not a
#: hostname - it would have been pasted straight into a From address.
_HOSTNAME = re.compile(
    r"^(?!-)[A-Za-z0-9-]{1,63}(?<!-)(?:\.(?!-)[A-Za-z0-9-]{1,63}(?<!-))+$"
)


def platform_domain_problem(domain: Optional[str]) -> Optional[str]:
    """
    What is wrong with the platform's sending domain, or None when it is usable.

    Called at startup as well as from the resolver: a bare domain here would mean
    every workspace on the platform key sends from the apex, and the only place
    that is visible is the recipient's inbox.

    The value is parsed, not counted. It has to be a hostname on its own - a
    scheme, a port, a path or a trailing dot is refused - because whatever is here
    ends up between the "@" and the end of a From address, and a value that merely
    contains a domain would produce a header no mail server will parse.
    """
    value = domain or ""
    if value != value.strip() or any(character.isspace() for character in value):
        return (
            f"PLATFORM_SENDING_DOMAIN is {domain!r}, which has whitespace around or inside it. "
            f"It must be a domain and nothing else, such as 'send.example.com'."
        )
    if not _HOSTNAME.match(value):
        return (
            f"PLATFORM_SENDING_DOMAIN is {domain!r}, which is not a bare hostname. It must be "
            f"a domain and nothing else - no scheme, no port, no path, no trailing dot - such "
            f"as 'send.example.com'. Anything else ends up inside the From address of every "
            f"message sent on the platform key."
        )
    labels = value.split(".")
    if len(labels) < MIN_PLATFORM_DOMAIN_LABELS:
        return (
            f"PLATFORM_SENDING_DOMAIN is {domain!r}, which is not a subdomain. "
            f"Platform email must send from a subdomain dedicated to sending, such as "
            f"'send.example.com', so the apex domain's reputation and its SPF and DKIM "
            f"records are left alone."
        )
    return None


def _display_name(name: str) -> str:
    """A display name safe to put in a From header."""
    cleaned = " ".join((name or "").split())
    if not cleaned:
        return ""
    if _SAFE_NAME.match(cleaned):
        return cleaned
    return '"' + cleaned.replace('"', "") + '"'


def _local_part(tenant: Tenant) -> str:
    """A stable, readable local part for the workspace on the platform domain."""
    slug = _SLUG_STRIP.sub("-", (tenant.name or "").lower()).strip("-")
    if not slug:
        return f"workspace-{tenant.id}"
    return slug[:40]


def sender_identity(db: Session, tenant_id: int) -> SenderIdentity:
    """
    The From identity for this workspace, and which mode it is in.

    Raises SenderIdentityNotConfigured rather than falling back to a constant: a
    workspace that has brought its own key but no From address would otherwise
    send from the platform identity on its own account, which Resend rejects at
    best and which would misattribute the message at worst.
    """
    tenant = db.query(Tenant).filter(Tenant.id == tenant_id).first()
    if tenant is None:
        raise SenderIdentityNotConfigured(f"Workspace {tenant_id} does not exist.")

    name = _display_name(tenant.email_from_name or tenant.name or f"Workspace {tenant.id}")

    if tenant.resend_api_key:
        address = (tenant.email_from_address or "").strip()
        if not address:
            raise SenderIdentityNotConfigured(
                "This workspace has its own Resend key but no sending address. Set the "
                "address it has verified in its own Resend account (workspace settings, "
                "email), or remove the key to send on the platform identity."
            )
        header = f"{name} <{address}>" if name else address
        return SenderIdentity(header=header, address=address, name=name, mode=SendingMode.OWN_DOMAIN)

    problem = platform_domain_problem(settings.PLATFORM_SENDING_DOMAIN)
    if problem:
        raise SenderIdentityNotConfigured(problem)
    if not settings.PLATFORM_SENDING_DOMAIN_VERIFIED:
        # Sending from a domain nobody verified bounces or is dropped, and the
        # sender never learns: the API accepted the message. Refusing is the
        # only honest answer until an operator confirms the domain is real.
        raise SenderIdentityNotConfigured(
            f"Platform email is not configured: {settings.PLATFORM_SENDING_DOMAIN} has not "
            f"been confirmed as a verified sending domain in the platform Resend account. "
            f"Set PLATFORM_SENDING_DOMAIN to a domain verified there and "
            f"PLATFORM_SENDING_DOMAIN_VERIFIED=true. A workspace with its own Resend key "
            f"and address is unaffected."
        )

    address = f"{_local_part(tenant)}@{settings.PLATFORM_SENDING_DOMAIN}"
    header = f"{name} <{address}>" if name else address
    return SenderIdentity(header=header, address=address, name=name, mode=SendingMode.PLATFORM)


def sending_mode(db: Session, tenant_id: int) -> SendingMode:
    """The mode alone, for the settings screen, without raising on a missing address."""
    tenant = db.query(Tenant).filter(Tenant.id == tenant_id).first()
    if tenant is not None and tenant.resend_api_key:
        return SendingMode.OWN_DOMAIN
    return SendingMode.PLATFORM
