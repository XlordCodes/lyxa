# app/services/record_merge.py
"""
Two records that are one person, or one firm, becoming one record.

Importing the same list twice, or the same person writing in from two numbers,
leaves two rows that are the same customer. Until now the product refused to
create a duplicate it noticed at the door (contact_service._duplicate_refusal) and
had nothing to say about the ones already inside.

Two things live here, and they are deliberately separate:

* finding candidates - a pair that might be one record, with the reason each pair
  is on the list, because "these two look alike" is not something a person can act
  on;
* merging them - moving everything that points at the loser onto the winner, in
  one transaction, and leaving the loser as a pointer rather than a hole.

What a merge does not do: it does not delete. The invoices, the thread, the notes
and the audit trail still name the row that was folded in, and a merge that
removed the row would make its own trail unreadable. The loser keeps its id, gains
`deleted_at` and `merged_into_id`, and stops being a live record.

Which record wins is the person's decision, not ours: the route takes both ids.
The one thing this module decides is what "the same" means, and it says why.
"""

from datetime import datetime, timezone
from typing import Any, Dict, List, Optional

from sqlalchemy import func, or_
from sqlalchemy.orm import Session

from app.core.errors import Refusal
from app.core.phones import normalise_phone, phone_forms
from app.models.activity import Activity
from app.models.bulk import BulkMessage
from app.models.chat import Message
from app.models.company import Company, ContactCompany
from app.models.consent import ConsentEvent
from app.models.crm import Contact, Deal, Lead
from app.models.dunning import InvoiceReminder
from app.models.finance import Invoice
from app.models.recurring import InvoiceSchedule
from app.models.page_view import PageView
from app.models.quote import Quote
from app.models.task import Task

#: Every table that points at a contact, and what to do with its rows on a merge.
#: A table missing from this list is a table whose history a merge silently drops,
#: which is why a test asserts each one moved rather than trusting this comment.
CONTACT_LINKS: tuple[tuple[str, Any], ...] = (
    ("leads", Lead),
    ("deals", Deal),
    ("invoices", Invoice),
    ("invoice_schedules", InvoiceSchedule),
    ("invoice_reminders", InvoiceReminder),
    ("quotes", Quote),
    ("messages", Message),
    ("tasks", Task),
    ("consent_events", ConsentEvent),
    ("activities", Activity),
    ("bulk_messages", BulkMessage),
    ("page_views", PageView),
)

#: The tables whose row is a pair rather than a reference: moving the loser's row
#: onto the winner can collide with one the winner already has, so the collision
#: is what decides, not the move.
CONTACT_PAIRS: tuple[tuple[str, str], ...] = (("contact_companies", "contact_id"),)


def _live(query):
    """Only the records that are still records."""
    return query.filter(Contact.deleted_at.is_(None))


#: Every table that points at a company. Same rule as the contacts list: a table
#: missing from here is a table whose history a merge drops.
COMPANY_LINKS: tuple[tuple[str, Any], ...] = (
    ("quotes", Quote),
    ("contact_companies", ContactCompany),
)


def candidates(db: Session, tenant_id: int, limit: int = 50) -> List[Dict[str, Any]]:
    """
    Pairs of live contacts in this workspace that may be one person, and why.

    Three reasons, in the order a person would trust them: the same number written
    two ways, the same email address in different case, and the same name with a
    number or address that differs only in spelling. A pair is reported once, with
    every reason that applies, because two reasons are a stronger case than one.

    Each reason is a sentence a person reads on the screen, so each one is written
    as one: a capital, the value named in plain words, and a full stop. The page
    prints them in order and nothing else, which is why the punctuation and the
    wording live here rather than in the page.
    """
    live = _live(db.query(Contact).filter(Contact.tenant_id == tenant_id)).all()
    by_id = {row.id: row for row in live}
    pairs: Dict[tuple[int, int], set[str]] = {}

    def note(a: int, b: int, reason: str) -> None:
        key = (a, b) if a < b else (b, a)
        pairs.setdefault(key, set()).add(reason)

    # The same number, however it was typed. normalise_phone says which spelling a
    # number means, so "98765 43210" and "+919876543210" are one key.
    by_number: Dict[str, List[int]] = {}
    by_email: Dict[str, List[int]] = {}
    by_name: Dict[str, List[int]] = {}
    for row in live:
        number = normalise_phone(row.phone) if row.phone else None
        if number:
            by_number.setdefault(number, []).append(row.id)
        if row.email:
            by_email.setdefault(row.email.strip().lower(), []).append(row.id)
        if row.name:
            by_name.setdefault(row.name.strip().lower(), []).append(row.id)

    for number, ids in by_number.items():
        for other in ids[1:]:
            note(ids[0], other, f"Same phone number: {number}.")
    for email, ids in by_email.items():
        for other in ids[1:]:
            note(ids[0], other, f"Same email address: {email}.")
    for name, ids in by_name.items():
        for other in ids[1:]:
            # The stored spelling, not the lowercased key: a reason that reads
            # "meera textiles" is a reason somebody has to retype to check.
            note(ids[0], other, f"Same name: {by_id[ids[0]].name}.")

    found = []
    for (a, b), reasons in pairs.items():
        first, second = by_id[a], by_id[b]
        found.append(
            {
                "keep": {"id": first.id, "name": first.name, "phone": first.phone, "email": first.email},
                "other": {"id": second.id, "name": second.name, "phone": second.phone, "email": second.email},
                "reasons": sorted(reasons),
            }
        )
        if len(found) >= limit:
            break
    return found


def merge(
    db: Session,
    tenant_id: int,
    winner_id: int,
    loser_id: int,
    actor_id: Optional[int] = None,
) -> Dict[str, Any]:
    """
    Fold the loser into the winner, in one transaction, and say what moved.

    The order matters. Everything that points at the loser moves first, while the
    loser is still a live record; the loser is marked last, so a failure anywhere
    leaves both records exactly as they were. The caller commits.
    """
    from app.services.audit_service import AuditService

    if winner_id == loser_id:
        raise Refusal("A record cannot be merged into itself.", status_code=409)
    rows = {
        row.id: row
        for row in _live(db.query(Contact).filter(
            Contact.tenant_id == tenant_id, Contact.id.in_([winner_id, loser_id])
        ))
    }
    winner, loser = rows.get(winner_id), rows.get(loser_id)
    if winner is None or loser is None:
        # 404, not 400: the same answer for "not in this workspace" as for "no such
        # record", so a stranger cannot learn which ids are real.
        raise Refusal(
            "Both records have to be live contacts in this workspace.", status_code=404
        )

    moved: Dict[str, int] = {}
    for table, model in CONTACT_LINKS:
        result = db.query(model).filter(model.contact_id == loser_id).update(
            {model.contact_id: winner_id}, synchronize_session=False
        )
        if result:
            moved[table] = result

    kept, dropped = _move_pairs(db, ContactCompany, ContactCompany.contact_id, winner_id, loser_id)
    if kept or dropped:
        moved["contact_companies"] = kept
        moved["contact_companies (already on the winner)"] = dropped

    # A lead that names the loser by phone or email as well as by contact_id would
    # otherwise still resolve to the folded-in row.
    leads_moved = (
        db.query(Lead)
        .filter(Lead.tenant_id == tenant_id, Lead.contact_id == loser_id)
        .update({Lead.contact_id: winner_id}, synchronize_session=False)
    )
    if leads_moved:
        moved["leads"] = moved.get("leads", 0) + leads_moved

    loser.deleted_at = datetime.now(timezone.utc)
    loser.merged_into_id = winner.id
    db.flush()

    AuditService(db).log_event(
        actor_id=actor_id,
        entity="Contact",
        entity_id=winner.id,
        action="merge",
        changes={
            "merged_from": {"old": None, "new": loser.id},
            "moved": {"old": None, "new": moved},
        },
        tenant_id=tenant_id,
    )
    # The merge is one operation, so it owns its transaction: the audit row and
    # every moved row land together or not at all.
    db.commit()
    return {"kept": winner.id, "merged": loser.id, "moved": moved}


def _move_pairs(db: Session, model, column, winner_id: int, loser_id: int):
    """
    Move the loser's pair rows, dropping the ones the winner already has.

    A pair row says "this contact is at this company". The winner may already be at
    the company the loser was at, and the pair is unique on (contact_id,
    company_id): moving blindly would fail the constraint and take the whole merge
    down with it.
    """
    winner_ids = [
        getattr(row, column.key) for row in db.query(model).filter(column == winner_id).all()
    ]
    dropped = 0
    if winner_ids:
        dropped = (
            db.query(model)
            .filter(column == loser_id, getattr(model, "company_id") == model.company_id)
            .filter(model.company_id.in_(winner_ids))
            .delete(synchronize_session=False)
        )
    kept = db.query(model).filter(column == loser_id).update(
        {column: winner_id}, synchronize_session=False
    )
    return kept, dropped


def company_candidates(db: Session, tenant_id: int, limit: int = 50) -> List[Dict[str, Any]]:
    """
    Pairs of live companies in this workspace that may be one firm, and why.

    Two reasons, each written as the sentence the screen prints, and the second is
    the one that matters: the same registrable domain, which is what a company's
    identity actually is, and the same name,
    which is what catches "Acme Pvt Ltd" typed twice with different domains. The
    domain is compared lowercased and without "www", because a firm that moved to
    a new domain is a merge somebody has to decide, not one a spelling decides.
    """
    live = (
        db.query(Company)
        .filter(Company.tenant_id == tenant_id, Company.deleted_at.is_(None))
        .all()
    )
    by_id = {row.id: row for row in live}
    pairs: Dict[tuple[int, int], set[str]] = {}

    def note(a: int, b: int, reason: str) -> None:
        key = (a, b) if a < b else (b, a)
        pairs.setdefault(key, set()).add(reason)

    by_domain: Dict[str, List[int]] = {}
    by_name: Dict[str, List[int]] = {}
    for row in live:
        if row.domain:
            domain = row.domain.strip().lower().removeprefix("www.")
            if domain:
                by_domain.setdefault(domain, []).append(row.id)
        if row.name:
            by_name.setdefault(row.name.strip().lower(), []).append(row.id)

    for domain, ids in by_domain.items():
        for other in ids[1:]:
            note(ids[0], other, f"Same website: {domain}.")
    for name, ids in by_name.items():
        for other in ids[1:]:
            note(ids[0], other, f"Same name: {by_id[ids[0]].name}.")

    found = []
    for (a, b), reasons in pairs.items():
        first, second = by_id[a], by_id[b]
        found.append(
            {
                "keep": {"id": first.id, "name": first.name, "domain": first.domain},
                "other": {"id": second.id, "name": second.name, "domain": second.domain},
                "reasons": sorted(reasons),
            }
        )
        if len(found) >= limit:
            break
    return found


def merge_companies(
    db: Session,
    tenant_id: int,
    winner_id: int,
    loser_id: int,
    actor_id: Optional[int] = None,
) -> Dict[str, Any]:
    """Fold one company into another, moving its quotes and its people with it."""
    from app.services.audit_service import AuditService

    if winner_id == loser_id:
        raise Refusal("A record cannot be merged into itself.", status_code=409)
    rows = {
        row.id: row
        for row in db.query(Company).filter(
            Company.tenant_id == tenant_id,
            Company.id.in_([winner_id, loser_id]),
            Company.deleted_at.is_(None),
        )
    }
    winner, loser = rows.get(winner_id), rows.get(loser_id)
    if winner is None or loser is None:
        raise Refusal(
            "Both records have to be live companies in this workspace.", status_code=404
        )

    moved: Dict[str, int] = {}
    # The pair table first, and its collisions dropped: a person who was at both
    # records is at the winner once afterwards, not twice.
    winner_people = [
        row.contact_id
        for row in db.query(ContactCompany).filter(ContactCompany.company_id == winner_id).all()
    ]
    dropped = 0
    if winner_people:
        dropped = (
            db.query(ContactCompany)
            .filter(
                ContactCompany.company_id == loser_id,
                ContactCompany.contact_id.in_(winner_people),
            )
            .delete(synchronize_session=False)
        )
    if dropped:
        moved["contact_companies (already on the winner)"] = dropped
    for table, model in COMPANY_LINKS:
        result = db.query(model).filter(model.company_id == loser_id).update(
            {model.company_id: winner_id}, synchronize_session=False
        )
        if result:
            moved[table] = result

    loser.deleted_at = datetime.now(timezone.utc)
    loser.merged_into_id = winner.id
    db.flush()

    AuditService(db).log_event(
        actor_id=actor_id,
        entity="Company",
        entity_id=winner.id,
        action="merge",
        changes={
            "merged_from": {"old": None, "new": loser.id},
            "moved": {"old": None, "new": moved},
        },
        tenant_id=tenant_id,
    )
    # The merge is one operation, so it owns its transaction: the audit row and
    # every moved row land together or not at all.
    db.commit()
    return {"kept": winner.id, "merged": loser.id, "moved": moved}



#: How far a merge chain is followed before we call it broken. A chain is one hop
#: per merge, so anything past this is a loop somebody wrote by hand, and answering
#: a request with a 500 because of it is worse than saying so.
MAX_MERGE_HOPS = 16


def resolve_live(db: Session, tenant_id: int, contact_id: int):
    """
    The live contact this id means, following the merges.

    A link somebody saved months ago names a row that may since have been folded
    into another one. It should land on the person who exists, not on a tombstone,
    and following the chain rather than one hop matters because the survivor of one
    merge can be the loser of a later one.

    Returns ``(row, asked_id, was_merged)``, or ``(None, asked_id, False)`` when
    there is no such contact in this workspace. A cycle - which should never exist -
    stops the walk and answers with the last row it reached rather than looping.
    """
    asked = contact_id
    seen: set[int] = set()
    merged = False
    while True:
        row = (
            db.query(Contact)
            .filter(Contact.id == contact_id, Contact.tenant_id == tenant_id)
            .first()
        )
        if row is None:
            return None, asked, merged
        if row.merged_into_id is None or row.merged_into_id in seen or len(seen) >= MAX_MERGE_HOPS:
            return row, asked, merged
        seen.add(row.id)
        contact_id = row.merged_into_id
        merged = True


def refuse_write_to_merged(db: Session, tenant_id: int, contact_id: int) -> None:
    """
    A write to a merged id is refused, naming the record that exists.

    A GET following a merge is helpful; a PUT landing on a record the client did
    not name is a surprise that changes somebody else's data. The message carries
    the survivor's id so the client can retry deliberately.
    """
    row = (
        db.query(Contact)
        .filter(Contact.id == contact_id, Contact.tenant_id == tenant_id)
        .first()
    )
    if row is None or row.merged_into_id is None:
        return
    survivor, _asked, _merged = resolve_live(db, tenant_id, contact_id)
    target = survivor.id if survivor is not None else row.merged_into_id
    raise Refusal(
        f"Contact {contact_id} was merged into contact {target}, so it does not take "
        f"changes. Change contact {target} instead.",
        status_code=409,
    )
