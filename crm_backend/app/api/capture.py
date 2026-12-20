# app/api/capture.py
"""
Module: Lead Capture API
Context: The form a shop puts on its own website

One public route and three that a member uses to set the form up. The public one
is the only route in this product that writes for somebody who has not signed in,
so everything about it is deliberate: a body cap, a honeypot, two rate limits,
and one answer for every outcome.

The public answer never varies. A token that matches nothing, a form that is off,
a submission that tripped the honeypot and a lead that was written all answer
{"ok": true} with 200. Anything else would let a stranger enumerate tokens, and a
real token is a real shop.
"""

import json
import logging
from typing import Optional

from fastapi import APIRouter, Depends, Request
from pydantic import BaseModel
from sqlalchemy.orm import Session

from app.core.client_ip import client_ip as client_ip_of
from app.core.permissions import require_member
from app.database import get_db
from app.models.auth import User
from app.services import lead_capture

logger = logging.getLogger(__name__)

router = APIRouter()

#: The largest body this route will look at. A stranger cannot make the server
#: hold a megabyte per request, and a real enquiry is a few hundred characters.
MAX_BODY = 16_384

async def _fields(request: Request) -> dict:
    """
    The submission, in this product's vocabulary, from whatever shape it came in.

    A plain HTML form posts a form body with the shop's own field names; a script
    posts JSON. Both are read here and mapped through the same alias table, so a
    shop that changes only its form's action URL keeps its own field names. A
    body over the cap is not read at all - it answers like everything else and
    writes nothing.
    """
    length = request.headers.get("content-length")
    if length and length.isdigit() and int(length) > MAX_BODY:
        logger.info("lead capture body over the cap", extra={"length": length})
        return {canonical: "" for canonical in lead_capture.ALIASES}

    kind = (request.headers.get("content-type") or "").split(";")[0].strip().lower()
    raw: dict = {}
    if kind in ("application/x-www-form-urlencoded", "multipart/form-data"):
        posted = await request.form()
        raw = {key: posted.get(key) for key in posted.keys()}
    else:
        try:
            parsed = json.loads(await request.body() or b"{}")
        except (ValueError, UnicodeDecodeError):
            parsed = {}
        if isinstance(parsed, dict):
            raw = parsed

    return lead_capture.map_fields(raw)


class CaptureAccepted(BaseModel):
    """What a stranger's submission is answered with, whatever happened to it."""

    ok: bool


class FormOut(BaseModel):
    """What a member sees about their own form."""

    token: str
    label: str
    enabled: bool
    #: How many enquiries a ceiling refused in the last hour. Shown, because a
    #: lead capture tool that loses an enquiry in silence is worse than one that
    #: admits it. None means the counter could not be read, not zero.
    held_back_last_hour: Optional[int] = None


@router.post("/capture/{token}", response_model=CaptureAccepted)
async def submit_lead_capture(
    token: str,
    request: Request,
    db: Session = Depends(get_db),
):
    """
    One submission from a form on a shop's website.

    No auth, so everything below is the abuse story: the ceiling per network and
    per form, the honeypot, the body cap, the field caps, and the single answer.
    Nothing this route returns says which token is real.
    """
    fields = await _fields(request)
    return await lead_capture.submit(
        db,
        token,
        name=fields["name"],
        phone=fields["phone"],
        email=fields["email"],
        message=fields["message"],
        honeypot=fields["website"],
        client_ip=client_ip_of(request),
        source="web_form",
        visitor_id=fields.get("visitor_id", ""),
    )


@router.post("/capture/hook/{token}", response_model=CaptureAccepted)
async def submit_lead_webhook(
    token: str,
    request: Request,
    db: Session = Depends(get_db),
):
    """
    The same door, for a shop that posts JSON instead of a form.

    A website built after the form era, a Zapier step, a script on the shop's own
    server - each of those posts JSON, and none of them should have to speak the
    hosted form's shape. Everything else is the form door: the same ceilings, the
    same body cap, the same honeypot field if one is posted, and the same single
    answer, so a stranger still cannot use this to find out which tokens exist.
    """
    fields = await _fields(request)
    return await lead_capture.submit(
        db,
        token,
        name=fields["name"],
        phone=fields["phone"],
        email=fields["email"],
        message=fields["message"],
        honeypot=fields["website"],
        client_ip=client_ip_of(request),
        source="webhook",
        visitor_id=fields.get("visitor_id", ""),
    )


@router.get("/capture/form", response_model=FormOut)
def get_capture_form(
    db: Session = Depends(get_db),
    current_user: User = Depends(require_member()),
):
    """The workspace's form, created off if it has none."""
    form = lead_capture.ensure_form(db, current_user.tenant_id, current_user.id)
    return {
        "token": form.token,
        "label": form.label,
        "enabled": form.enabled,
        "held_back_last_hour": lead_capture.held_back_last_hour(form.id),
    }


@router.post("/capture/form/enable", response_model=FormOut)
def enable_capture_form(
    db: Session = Depends(get_db),
    current_user: User = Depends(require_member()),
):
    """Turn the form on. Until this is called it accepts nothing."""
    form = lead_capture.set_enabled(db, current_user.tenant_id, True)
    return {"token": form.token, "label": form.label, "enabled": form.enabled}


@router.post("/capture/form/disable", response_model=FormOut)
def disable_capture_form(
    db: Session = Depends(get_db),
    current_user: User = Depends(require_member()),
):
    """Turn it off. A submission to an off form answers like an unknown token."""
    form = lead_capture.set_enabled(db, current_user.tenant_id, False)
    return {"token": form.token, "label": form.label, "enabled": form.enabled}


@router.post("/capture/form/rotate", response_model=FormOut)
def rotate_capture_form(
    db: Session = Depends(get_db),
    current_user: User = Depends(require_member()),
):
    """A new token, for a form that got scraped. The old one stops working."""
    form = lead_capture.rotate(db, current_user.tenant_id)
    return {"token": form.token, "label": form.label, "enabled": form.enabled}
