# app/api/portal.py
"""
The customer's own page, and the two routes a member uses to hand it out.

The public half has no session and no password: the person opening it is the
customer, not a user of the product, and asking them to sign in to see their own
invoice is how an invoice goes unseen. What protects it is the signed token in
app/services/portal_link.py, and what it shows is decided by the customer's own
invoices rather than by the token.
"""

import html
import logging
from decimal import Decimal
from typing import Optional

from fastapi import APIRouter, Depends, HTTPException, status
from fastapi.responses import HTMLResponse
from sqlalchemy.orm import Session

from app.core.config import settings
from app.core.permissions import require_member
from app.database import get_db, get_identity_db
from app.models.auth import User
from app.models.crm import Contact
from app.models.tenant import Tenant
from app.schemas.portal import PortalLinkOut
from app.services import portal, portal_link
from app.services.audit_service import AuditService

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
      main {{ max-width: 720px; margin: 8vh auto; background: #fff; border: 1px solid #E4E4E4; border-radius: 10px; padding: 28px; }}
      h1 {{ font-size: 19px; margin: 0 0 4px; }}
      p {{ margin: 0 0 10px; color: #4A4E55; }}
      table {{ width: 100%; border-collapse: collapse; margin-top: 18px; font-size: 14px; }}
      th, td {{ text-align: left; padding: 8px 6px; border-bottom: 1px solid #EEE; }}
      th {{ color: #686C73; font-weight: 500; }}
      td.num {{ text-align: right; font-variant-numeric: tabular-nums; }}
      .note {{ color: #686C73; font-size: 13px; }}
      .owed {{ font-weight: 600; }}
    </style>
  </head>
  <body>
    <main>
      <h1>{heading}</h1>
      <p>{body}</p>
      {table}
      <p class="note">{note}</p>
    </main>
  </body>
</html>
"""


def _money(amount, currency: Optional[str]) -> str:
    value = Decimal(str(amount or 0))
    code = (currency or "").strip().upper()
    text = f"{value:,.2f}"
    return f"{code} {text}".strip() if code else text


def _page(heading: str, body: str, table: str = "", note: str = "", status_code: int = 200) -> HTMLResponse:
    return HTMLResponse(
        PAGE.format(
            title=html.escape(heading),
            heading=html.escape(heading),
            body=html.escape(body),
            table=table,
            note=html.escape(note),
        ),
        status_code=status_code,
    )


def _base_url() -> str:
    return (settings.PUBLIC_BASE_URL or "").rstrip("/")


def _link_for(contact: Contact) -> str:
    token = portal_link.make_token(contact.tenant_id, contact.id, int(contact.portal_version or 0))
    return f"{_base_url()}/v1/api/portal/{token}"


def _contact(db: Session, tenant_id: int, contact_id: int) -> Contact:
    contact = (
        db.query(Contact)
        .filter(Contact.id == contact_id, Contact.tenant_id == tenant_id)
        .first()
    )
    if contact is None:
        # Another workspace's customer answers like one that never existed.
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Contact not found")
    return contact


@router.get("/contacts/{contact_id}/portal-link", response_model=PortalLinkOut)
def read_portal_link(
    contact_id: int,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_member()),
):
    """
    The customer's own page, as a link to send them.

    Nothing is stored: the link is a signed token naming this customer at the
    current version, so asking for it twice hands back the same link rather than
    creating a second one that also works.
    """
    contact = _contact(db, current_user.tenant_id, contact_id)
    return PortalLinkOut(url=_link_for(contact))


@router.post("/contacts/{contact_id}/portal-link/revoke", response_model=PortalLinkOut)
def revoke_portal_link(
    contact_id: int,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_member()),
):
    """
    Call back every portal link sent to this customer, and hand back the new one.

    The version on the customer goes up, which is what makes every link already
    in somebody's inbox stop working. The replacement comes back in the same
    answer, because the usual reason for cancelling a link is that it went to the
    wrong address.
    """
    contact = _contact(db, current_user.tenant_id, contact_id)
    before = int(contact.portal_version or 0)
    contact.portal_version = before + 1
    AuditService(db).log_event(
        actor_id=current_user.id,
        entity="Contact",
        entity_id=contact.id,
        action="update",
        changes={"portal_version": {"old": before, "new": contact.portal_version}},
        tenant_id=current_user.tenant_id,
    )
    db.commit()
    db.refresh(contact)
    return PortalLinkOut(url=_link_for(contact))


@router.get("/portal/{token}", response_class=HTMLResponse)
def portal_page(token: str, db: Session = Depends(get_identity_db)):
    """
    What this customer owes, and what they have already settled.

    Every state is answered here rather than by a redirect: a customer opening a
    link to a cancelled one should be told the business called it back, not shown
    an error that blames their mail client.
    """
    try:
        contact, rows = portal.describe(db, token)
    except portal_link.PortalLinkRevoked:
        return _page(
            "This link was cancelled",
            "The business cancelled this link, so it no longer shows anything.",
            note="Ask them to send a new one, or reply to the message you received.",
            status_code=410,
        )
    except portal_link.PortalLinkError:
        return _page(
            "This link is not valid",
            "We could not read this link. It may have been shortened or edited by your mail client.",
            note="Ask the business to send the link again.",
            status_code=404,
        )

    tenant = db.query(Tenant).filter(Tenant.id == contact.tenant_id).first()
    business = (tenant.legal_name or tenant.name) if tenant else "This business"

    if not rows:
        return _page(
            business,
            "There are no invoices on this account.",
            note="This page shows only what this business has billed you.",
        )

    body_rows = []
    for row in rows:
        state = "Cancelled" if row["cancelled"] else row["status"]
        balance = _money(row["balance"], row["currency"])
        owed_class = ' class="num owed"' if row["balance"] and row["balance"] > 0 else ' class="num"'
        body_rows.append(
            "<tr>"
            f"<td>{html.escape(str(row['number']))}</td>"
            f"<td>{html.escape(str(state))}</td>"
            f"<td class=\"num\">{html.escape(_money(row['total'], row['currency']))}</td>"
            f"<td{owed_class}>{html.escape(balance)}</td>"
            "</tr>"
        )
    table = (
        "<table><thead><tr><th>Invoice</th><th>Status</th><th>Total</th><th>Still owed</th></tr></thead>"
        f"<tbody>{''.join(body_rows)}</tbody></table>"
    )
    return _page(
        business,
        "What this business has billed you, and what is still owed.",
        table=table,
        note="This page shows only what this business has billed you.",
    )
