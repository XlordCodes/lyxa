# app/services/contact_bulk.py
"""
Module: Contacts in bulk
Context: Acting on a selection of customers.

The leads screens have had bulk actions for a while; contacts had export and a
single delete. A selection is what an import produces, and doing it one row at a
time is the work this exists to remove.

Three rules, and the first is the one everything else hangs on:

- **A selection is all or nothing.** If any id is not a live contact in this
  workspace, nothing is applied and the answer is the same 404 a made-up id gets.
  Skipping the stranger's id and changing the rest would let a caller learn which
  ids are real by watching what changed.
- **Assigning is the bulk edit that makes sense.** Changing one field across
  twenty records is a data-entry accident waiting to happen; handing twenty
  customers to a colleague is what a person actually does to a selection.
- **A delete refuses before it deletes.** A customer with deals in the pipeline or
  an active invoice schedule cannot be deleted one at a time, so it cannot be
  deleted in a selection either - and the refusal names how many of the selection
  are blocked, because "one of these twenty" is not an answer somebody can act on.
"""

from typing import Iterable, List, Optional, Sequence

from sqlalchemy.orm import Session

from app.models.auth import User
from app.models.crm import Contact, Deal, Lead
from app.models.finance import Invoice
from app.models.recurring import InvoiceSchedule
from app.services.audit_service import AuditService
from app.services.tags import TagRefused, attach as attach_tag

#: How many ids one request may name. A selection is a screen's worth of rows, not
#: an import: past this the caller wants the import path, which reports progress.
MAX_SELECTION = 500


class BulkRefused(Exception):
    """The selection cannot be acted on as it stands."""

    status_code = 400


class SelectionNotFound(BulkRefused):
    """An id in the selection is not a live contact in this workspace."""

    status_code = 404


def _selection(db: Session, tenant_id: int, contact_ids: Sequence[int]) -> List[Contact]:
    """
    The selected contacts, or a refusal naming the count that did not match.

    One query, then a comparison: asking the database per id would answer the same
    question more slowly, and the comparison is what makes "all or nothing" easy to
    see.
    """
    ids = [int(contact_id) for contact_id in contact_ids or []]
    if not ids:
        raise BulkRefused("Pick at least one customer.")
    if len(set(ids)) > MAX_SELECTION:
        raise BulkRefused(
            f"A selection is at most {MAX_SELECTION} customers. Use an import for more."
        )

    rows = (
        db.query(Contact)
        .filter(
            Contact.id.in_(set(ids)),
            Contact.tenant_id == tenant_id,
            Contact.deleted_at.is_(None),
        )
        .all()
    )
    found = {row.id for row in rows}
    missing = [contact_id for contact_id in set(ids) if contact_id not in found]
    if missing:
        # The same sentence a made-up id gets: the difference would tell a caller
        # which ids are real.
        raise SelectionNotFound("Contact not found")
    return rows


def _invalidate(tenant_id: int) -> None:
    """
    Drop the cached lists for this workspace.

    Called after the commit rather than before: a cache cleared for a write that
    then rolls back is a cache that refills with the old rows and looks correct.
    """
    from app.core.cache import invalidate_cache
    import asyncio

    try:
        asyncio.run(invalidate_cache(f"contacts:{tenant_id}:*"))
    except RuntimeError:
        # Already inside a loop (the API's own): the cache will expire on its own
        # and a stale page for a minute is better than a failed write.
        pass


def assign(
    db: Session,
    tenant_id: int,
    contact_ids: Sequence[int],
    owner_id: int,
    actor_id: Optional[int] = None,
) -> int:
    """Hand every selected customer to one person. Returns how many moved."""
    # The selection first: an empty or foreign selection is the more basic
    # problem, and answering "that person is not in this workspace" for it sends
    # somebody to look at the wrong thing.
    contacts = _selection(db, tenant_id, contact_ids)

    owner = db.query(User).filter(User.id == owner_id).first()
    if owner is None or owner.tenant_id != tenant_id:
        # A stranger's user id is not a 404 here: the caller named a colleague who
        # does not exist for them, and "not in this workspace" is the whole fact.
        raise BulkRefused("That person is not in this workspace.")
    moved = 0
    audit = AuditService(db)
    for contact in contacts:
        if contact.owner_id == owner_id:
            continue
        before = contact.owner_id
        contact.owner_id = owner_id
        moved += 1
        audit.log_event(
            actor_id=actor_id,
            entity="Contact",
            entity_id=contact.id,
            action="update",
            changes={"owner_id": {"before": before, "after": owner_id}},
            tenant_id=tenant_id,
        )
    db.commit()
    _invalidate(tenant_id)
    return moved


def tag(
    db: Session,
    tenant_id: int,
    contact_ids: Sequence[int],
    name: Optional[str] = None,
    tag_id: Optional[int] = None,
    actor_id: Optional[int] = None,
) -> int:
    """
    Put one label on every selected customer. Returns how many newly carry it.

    The label is created once if it is new, rather than once per record: a bulk
    tag that made twenty tags called "trade fair" would be the bug.
    """
    contacts = _selection(db, tenant_id, contact_ids)
    labelled = 0
    try:
        for contact in contacts:
            _tag, is_new = attach_tag(
                db,
                tenant_id,
                "contact",
                contact.id,
                name=name,
                tag_id=tag_id,
                user_id=actor_id,
            )
            if is_new:
                labelled += 1
    except TagRefused as refused:
        db.rollback()
        raise BulkRefused(str(refused))
    _invalidate(tenant_id)
    return labelled


def blockers(db: Session, tenant_id: int, contact_ids: Sequence[int]) -> List[str]:
    """
    Why a selection cannot be deleted, as sentences naming the customers.

    Answered before anything is written, so a selection that cannot go through
    changes nothing at all rather than stopping halfway.
    """
    reasons: List[str] = []
    for contact in _selection(db, tenant_id, contact_ids):
        deals = (
            db.query(Deal)
            .filter(Deal.contact_id == contact.id, Deal.tenant_id == tenant_id)
            .count()
        )
        if deals:
            reasons.append(
                f"{contact.name} has {deals} deal{'s' if deals != 1 else ''} in the pipeline"
            )
            continue
        schedules = (
            db.query(InvoiceSchedule)
            .filter(
                InvoiceSchedule.contact_id == contact.id,
                InvoiceSchedule.tenant_id == tenant_id,
                InvoiceSchedule.status == "active",
            )
            .count()
        )
        if schedules:
            reasons.append(
                f"{contact.name} has {schedules} active invoice schedule"
                f"{'s' if schedules != 1 else ''}"
            )
    return reasons


def delete(
    db: Session,
    tenant_id: int,
    contact_ids: Sequence[int],
    actor_id: Optional[int] = None,
) -> int:
    """
    Delete every selected customer, or none of them.

    The rules a single delete holds are the same ones here: a lead pointing at the
    customer is detached, an invoice keeps the name it was issued under, and a
    customer with deals or a live schedule stops the whole selection before
    anything is written.
    """
    contacts = _selection(db, tenant_id, contact_ids)
    reasons = blockers(db, tenant_id, contact_ids)
    if reasons:
        raise BulkRefused(
            "Nothing was deleted. " + "; ".join(reasons) + "."
        )

    audit = AuditService(db)
    for contact in contacts:
        db.query(Lead).filter(
            Lead.contact_id == contact.id, Lead.tenant_id == tenant_id
        ).update({Lead.contact_id: None}, synchronize_session=False)

        for invoice in (
            db.query(Invoice)
            .filter(Invoice.contact_id == contact.id, Invoice.tenant_id == tenant_id)
            .all()
        ):
            if not invoice.recipient_name:
                invoice.recipient_name = contact.name

        audit.log_event(
            actor_id=actor_id,
            entity="Contact",
            entity_id=contact.id,
            action="delete",
            changes={"name": contact.name, "email": contact.email, "phone": contact.phone},
            tenant_id=tenant_id,
        )
        db.delete(contact)

    db.commit()
    _invalidate(tenant_id)
    return len(contacts)
