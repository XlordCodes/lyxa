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

import logging

from fastapi import APIRouter, Depends, HTTPException, Request, status
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from app.core.client_ip import client_ip as client_ip_of
from app.core.errors import Refusal
from app.core.permissions import require_member
from app.database import get_db
from app.models.auth import User
from app.services import lead_capture

logger = logging.getLogger(__name__)

router = APIRouter()

#: The largest body this route will look at, in characters across all fields. A
#: stranger cannot make the server hold a megabyte per request, and a real
#: enquiry is a few hundred characters.
MAX_FIELD = 2000


class CaptureSubmission(BaseModel):
    """What a form on a shop's website sends."""

    name: str = Field("", max_length=200)
    phone: str = Field("", max_length=32)
    email: str = Field("", max_length=255)
    message: str = Field("", max_length=MAX_FIELD)
    #: The honeypot. Hidden from people in the form's own CSS; anything that
    #: fills it is not a person.
    website: str = Field("", max_length=200)


class FormOut(BaseModel):
    """What a member sees about their own form."""

    token: str
    label: str
    enabled: bool


@router.post("/capture/{token}")
async def submit_lead_capture(
    token: str,
    payload: CaptureSubmission,
    request: Request,
    db: Session = Depends(get_db),
):
    """
    One submission from a form on a shop's website.

    No auth, so everything below is the abuse story: the ceiling per network and
    per form, the honeypot, the field caps on the model, and the single answer.
    """
    return await lead_capture.submit(
        db,
        token,
        name=payload.name,
        phone=payload.phone,
        email=payload.email,
        message=payload.message,
        honeypot=payload.website,
        client_ip=client_ip_of(request),
    )


@router.get("/capture/form", response_model=FormOut)
def get_capture_form(
    db: Session = Depends(get_db),
    current_user: User = Depends(require_member()),
):
    """The workspace's form, created off if it has none."""
    form = lead_capture.ensure_form(db, current_user.tenant_id, current_user.id)
    return {"token": form.token, "label": form.label, "enabled": form.enabled}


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
