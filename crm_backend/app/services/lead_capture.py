# app/services/lead_capture.py
"""
Module: Lead Capture
Context: A form on a shop's own website that writes one lead

The first public write endpoint in this product, so the abuse story is the
design, not a later hardening pass:

* **Off by default.** A workspace has a form the moment it asks for one, and it
  accepts nothing until it is turned on. Nothing about a migration turns it on.
* **Two ceilings, both per hour.** One per network and one per form. Either can
  refuse, and neither can be raised by the other.
* **A honeypot.** A field a browser fills in and a person does not, hidden from
  the eye and from a screen reader. A submission carrying it is answered exactly
  as a good one is and stored nowhere - telling a bot it was caught only teaches
  the next bot.
* **A body cap.** The route refuses a body over the limit before any of this
  runs, so a stranger cannot make the server hold a megabyte per request.
* **One answer.** A token that matches nothing, a form that is off, a submission
  caught by the honeypot, a submission over a ceiling and a lead that was written
  all answer the same thing, with the same status and in the same time. Anything
  else - a 404 for a fake token and a 200 for a real one, or a 429 that only a
  real one can produce - would let a stranger find out which tokens exist, and
  therefore which shops are on this product.
"""

import asyncio
import logging
import secrets
import time
from datetime import datetime, timezone
from typing import Optional, Tuple

from fastapi import HTTPException
from sqlalchemy import func
from sqlalchemy.orm import Session

from app.core.cache import get_counter_sync, increment_counter
from app.core.context import set_tenant_id
from app.core.phones import normalise_phone
from app.database import apply_tenant_context, set_identity_lookup_mode
from app.models.crm import Lead
from app.models.lead_capture_form import LeadCaptureForm
from app.models.lead_provenance import LeadProvenance
from app.services import public_rate_limit

logger = logging.getLogger(__name__)

#: What every submission is answered with, whatever happened to it.
ACCEPTED = {"ok": True}

#: How long every answer takes, at least. The bodies are identical whatever
#: happened, but a write is more work than a 404, so without this the response
#: time is the oracle instead: an attacker with a curl loop can tell a real token
#: from a fake one by the clock. Both paths are padded to the same floor.
#: Measured on this machine: a write takes about 150ms end to end and a 404 about
#: 15ms, so the floor sits above the slower path rather than between the two. The
#: floor can only bound the difference while it dominates; if a slow database
#: ever pushes the write past it, the gap comes back and this number moves.
MIN_ANSWER_SECONDS = 0.25

#: How many submissions one form may take in an hour, and how many one network
#: may send to any form. The network ceiling is the SMALL one on purpose: a
#: stranger at one address must be refused at their own bucket before they can
#: spend a shop's whole allowance, or one address takes a shop's form offline.
FORM_HOURLY = 200
NETWORK_HOURLY = 1000

#: Where the submissions a ceiling refused are counted, per form and hour. A
#: lead capture tool cannot lose a real enquiry in silence: the shop is shown the
#: number, so "my form is quiet" is never the first sign.
HELD_PREFIX = "capture:held"

#: The field a person does not see. Named like a real one so a form-filler tries
#: it; the route never shows it, and its CSS hides it from anyone looking.
HONEYPOT_FIELD = "website"

#: The slowest real write this process has seen, in seconds.
#:
#: MIN_ANSWER_SECONDS is a floor, and a floor alone stops working on a slow
#: machine: if a write takes 0.46s on a loaded runner and a fake token is
#: answered in 0.25s, the clock tells them apart again and the floor has bought
#: nothing. So the floor rises to meet the slowest write recently seen, capped so
#: one pathological request cannot make every answer slow afterwards. The hosted
#: suite caught exactly this - a real token took 0.463s against a fake one's
#: 0.254s - and the honest fix is for the floor to follow the write, not for the
#: test to widen its tolerance.
_SLOWEST_WRITE_SECONDS = 0.0
SLOWEST_WRITE_CAP = 1.0


def held_key(form_id: int, now: Optional[datetime] = None) -> str:
    """The counter for the enquiries a ceiling refused in this hour."""
    hour = (now or datetime.now(timezone.utc)).strftime("%Y-%m-%dT%H")
    return f"{HELD_PREFIX}:{form_id}:{hour}"


def held_back_last_hour(form_id: int) -> Optional[int]:
    """How many were refused in this hour, or None when it cannot be counted."""
    return get_counter_sync(held_key(form_id))


#: What each field is called on somebody else's form.
#:
#: The whole point of the existing-form door is that a shop changes one line -
#: the form's action - and keeps the form it already has. That form's fields are
#: called your-name, mobile, e-mail or enquiry, because whoever built the page
#: named them. So the door accepts the names people actually use rather than
#: asking a shop to rename its own fields, and anything it does not recognise is
#: ignored rather than stored.
ALIASES = {
    "name": (
        "name", "full_name", "fullname", "your_name",
        "first_name", "firstname", "contact_name", "customer_name", "naam",
    ),
    "phone": (
        "phone", "mobile", "tel", "telephone", "phone_number", "mobile_number",
        "whatsapp", "contact_number", "cell", "mob",
    ),
    "email": ("email", "e_mail", "email_address", "mail", "emailaddress"),
    "message": (
        "message", "notes", "note", "enquiry", "enquiry_details", "query",
        "requirement", "requirements", "comments", "details", "description",
    ),
    "website": ("website", "url", "homepage", "company_website"),
    "visitor_id": ("visitor_id", "visitor", "lyxa_visitor"),
}

#: The value a field is capped at, whatever shape it arrived in.
FIELD_CAP = 2000


def map_fields(raw: dict) -> dict:
    """
    Any body, in this product's vocabulary.

    A form post, a JSON body, a provider's payload - each names its fields its
    own way. This reads the names it knows, ignores the rest, and returns every
    canonical field as text so nothing downstream has to wonder what it got.
    """
    out = {canonical: "" for canonical in ALIASES}
    if not isinstance(raw, dict):
        return out
    # Keys are compared with their spaces, hyphens and capitals folded out, so a
    # provider posting "Full Name", a page posting "your-name" and a script
    # posting "full_name" all reach the same field.
    lowered = {}
    for key, value in raw.items():
        if isinstance(key, str):
            folded = key.strip().lower().replace(" ", "_").replace("-", "_")
            lowered.setdefault(folded, value)
    for canonical, names in ALIASES.items():
        for name in names:
            if name in lowered:
                value = lowered[name]
                out[canonical] = (value if isinstance(value, str) else str(value or ""))[:FIELD_CAP]
                break
    return out


def _existing_lead(db: Session, tenant_id: int, phone: Optional[str], email: str):
    """
    The lead this person already is, if they are one.

    Many doors, one ledger: the same person writing in through the form and then
    through a webhook is one enquiry, not two rows a rep has to reconcile. The
    phone is compared canonically - it is the same number however it was typed -
    and the email case-insensitively. Nothing is merged on a name.
    """
    query = db.query(Lead).filter(Lead.tenant_id == tenant_id)
    if phone:
        found = query.filter(Lead.phone == phone).order_by(Lead.id.asc()).first()
        if found is not None:
            return found
    if email:
        found = (
            db.query(Lead)
            .filter(Lead.tenant_id == tenant_id, func.lower(Lead.email) == email.strip().lower())
            .order_by(Lead.id.asc())
            .first()
        )
        if found is not None:
            return found
    return None


def _new_token() -> str:
    return secrets.token_urlsafe(24)


def form_for_token(db: Session, token: str) -> Optional[LeadCaptureForm]:
    """
    The form a token names, across tenants.

    The token IS the identity on these doors: nobody has signed in, and the
    workspace is what the lookup is trying to find. So this reads across tenants
    the same way the sign-in lookup does, and the caller applies the tenant it
    finds before writing anything.
    """
    set_identity_lookup_mode(db)
    return db.query(LeadCaptureForm).filter(LeadCaptureForm.token == token).first()


def for_workspace(db: Session, tenant_id: int) -> Optional[LeadCaptureForm]:
    """The workspace's capture form, or None when it has never made one."""
    return (
        db.query(LeadCaptureForm)
        .filter(LeadCaptureForm.tenant_id == tenant_id)
        .first()
    )


def ensure_form(db: Session, tenant_id: int, user_id: Optional[int], label: str = "Website form") -> LeadCaptureForm:
    """The workspace's form, created off if it has none. Idempotent."""
    form = for_workspace(db, tenant_id)
    if form is not None:
        return form
    form = LeadCaptureForm(
        tenant_id=tenant_id,
        token=_new_token(),
        label=label,
        enabled=False,
        created_by=user_id,
    )
    db.add(form)
    db.commit()
    db.refresh(form)
    return form


def set_enabled(db: Session, tenant_id: int, enabled: bool) -> LeadCaptureForm:
    """Turn the form on or off, making it first if the workspace has none yet."""
    form = ensure_form(db, tenant_id, None)
    form.enabled = bool(enabled)
    db.commit()
    db.refresh(form)
    return form


def rotate(db: Session, tenant_id: int) -> LeadCaptureForm:
    """A new token. The old one answers like any other unknown token from now on."""
    form = ensure_form(db, tenant_id, None)
    form.token = _new_token()
    db.commit()
    db.refresh(form)
    return form


def _floor() -> float:
    """The minimum an answer may take: the constant, or the slowest write seen."""
    return min(SLOWEST_WRITE_CAP, max(MIN_ANSWER_SECONDS, _SLOWEST_WRITE_SECONDS))


async def _pad(started: float) -> None:
    """Wait out whatever is left of the floor every answer is held to."""
    left = _floor() - (time.monotonic() - started)
    if left > 0:
        await asyncio.sleep(left)


def _record_write(elapsed: float) -> None:
    """Remember a real write's duration, so the next fake answer can match it."""
    global _SLOWEST_WRITE_SECONDS
    _SLOWEST_WRITE_SECONDS = max(_SLOWEST_WRITE_SECONDS, min(SLOWEST_WRITE_CAP, elapsed))


async def submit(
    db: Session,
    token: str,
    *,
    name: str,
    phone: str = "",
    email: str = "",
    message: str = "",
    honeypot: str = "",
    client_ip: str = "unknown",
    source: str = "web_form",
    visitor_id: str = "",
) -> dict:
    """
    One submission, whatever it turns out to be.

    Returns the same body in every case: no such form, a form that is off, a
    caught bot, a ceiling, a submission with no name, and a lead that was
    written. Nothing about which of those happened leaves this function.
    """
    # The token IS the identity here: nobody has signed in, and the workspace is
    # what the lookup is trying to find. So this one query reads across tenants,
    # the same way the sign-in lookup does, and the tenant it finds is applied
    # before anything is written.
    started = time.monotonic()
    form = form_for_token(db, token)
    if form is None or not form.enabled:
        # Answered exactly like a lead that was written. A 404 here would be a
        # list of every shop using this product, one guess at a time.
        await _pad(started)
        return dict(ACCEPTED)
    set_tenant_id(form.tenant_id)
    apply_tenant_context(db)

    # Both ceilings, counted before anything is written. The form's is the
    # business limit; the network's is a flood stop well above it, because a
    # carrier address in this market can carry twenty real enquiries in an hour
    # and a small network ceiling would answer them 200 and store nothing.
    try:
        await public_rate_limit.check("capture-ip", client_ip, limit=NETWORK_HOURLY)
        await public_rate_limit.check("capture-form", str(form.id), limit=FORM_HOURLY)
    except HTTPException:
        # Over a ceiling: written nowhere, answered like a lead that was. A 429
        # only a real token can produce is the oracle the rest of this module
        # exists to close.
        logger.warning(
            "lead capture over a ceiling", extra={"form_id": form.id, "client_ip": client_ip}
        )
        # Unless it was plainly a bot, this was somebody's enquiry and the shop
        # wants to know it was there. The person who wrote it still gets the same
        # cheerful answer: telling a machine which ceiling it hit teaches it to
        # stay under that one.
        if not honeypot.strip() and (name or "").strip():
            await increment_counter(held_key(form.id), expire_seconds=7200)
        await _pad(started)
        return dict(ACCEPTED)

    if honeypot.strip():
        # A person cannot see this field, so whatever filled it was not a person.
        # Answered like a good submission and stored nowhere.
        logger.info("lead capture honeypot tripped", extra={"form_id": form.id})
        await _pad(started)
        return dict(ACCEPTED)

    clean_name = (name or "").strip()[:200]
    if not clean_name:
        # A person who left the name out gets the same answer as everyone else.
        # Refusing here would hand a stranger a real token: only a real one can
        # reach this line.
        logger.info("lead capture without a name", extra={"form_id": form.id})
        await _pad(started)
        return dict(ACCEPTED)

    phone_value = (phone or "").strip()
    canonical = normalise_phone(phone_value) if phone_value else None

    email_value = (email or "").strip()[:255]
    existing = _existing_lead(db, form.tenant_id, canonical, email_value)

    if existing is not None:
        # The person is already in this ledger. The enquiry still belongs on
        # their record, and the door they first came through stays the one that
        # says where they came from: a second door is not a second origin, and
        # overwriting it would make "first source" mean "latest source".
        lead = existing
        db.flush()
    else:
        # Nobody is behind a form submission, so the owner comes from the same
        # one place every other creation path asks. With auto-assign on that is
        # the next person in the rotation; off, the lead is left unowned on
        # purpose and the leads list shows it in the unowned filter.
        from app.services.lead_ownership import owner_for_new_lead, record_assignment

        lead = Lead(
            tenant_id=form.tenant_id,
            owner_id=owner_for_new_lead(db, form.tenant_id, creator_id=None),
            name=clean_name,
            phone=canonical or (phone_value or None),
            email=email_value or None,
            status="new",
        )
        db.add(lead)
        db.flush()
        record_assignment(db, lead, automatic=True)

    text = (message or "").strip()[:2000]
    if text:
        # What the person wrote belongs on the lead's own timeline, which is
        # where a note about a customer lives (activities, channel note).
        from datetime import datetime, timezone

        from app.models.activity import Activity

        db.add(
            Activity(
                tenant_id=form.tenant_id,
                channel="note",
                direction="inbound",
                occurred_at=datetime.now(timezone.utc),
                body=text,
                lead_id=lead.id,
            )
        )

    if existing is not None:
        # No second receipt: the first one is the one that answers where this
        # person came from. The views this browser made before it identified
        # itself belong to them now.
        db.commit()
        _stitch_views(db, form.tenant_id, visitor_id, lead)
        await _pad(started)
        return dict(ACCEPTED)

    db.add(
        LeadProvenance(
            tenant_id=form.tenant_id,
            lead_id=lead.id,
            source=source,
            source_file=f"{'form' if source == 'web_form' else source}:{form.id}",
            # The person filled the form in themselves, which is what
            # "customer_provided" means in this product's vocabulary - the one
            # basis a shop can honestly claim for a stranger who typed their own
            # details. Not "shared_list": nobody gave the shop a list.
            consent_basis="customer_provided",
        )
    )
    db.commit()
    _record_write(time.monotonic() - started)
    _stitch_views(db, form.tenant_id, visitor_id, lead)
    await _pad(started)
    return dict(ACCEPTED)


def _stitch_views(db: Session, tenant_id: int, visitor_id: str, lead) -> int:
    """
    Attach this browser's unnamed views to the person it just became.

    Best effort and after the write: an enquiry that landed is worth more than
    its page history, so a failure here is logged and never loses the lead.
    """
    if not (visitor_id or "").strip():
        return 0
    try:
        from app.services import page_views

        return page_views.stitch(db, tenant_id, visitor_id, lead)
    except Exception:  # noqa: BLE001 - the lead is written; this is the extra
        logger.exception("page view stitch failed", extra={"lead_id": getattr(lead, "id", None)})
        return 0
