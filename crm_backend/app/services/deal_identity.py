# app/services/deal_identity.py
"""
Whose deal it is, in one place.

A deal belongs to a lead or to a contact, never both and never neither. The rule
is enforced in two places - the check constraint on the table and the refusal in
the API - but it is *read* in more: the deals list, the deal detail, the export,
the close dialog and, once it exists, the forecast. Written once here for the
same reason app/core/clock.py exists: a rule this central that ends up in two
spellings is the bug it was meant to prevent, one refactor later.

Two things this module owns:

``resolve``
    Attach the names a screen needs - the lead it came from, the contact it is
    for - to a batch of deals, reading the contact through the lead when there is
    one and off the row when there is not.

``rehome_from_leads``
    What happens to a deal when its lead is deleted. A deal is a money record and
    a lead is where it came from, so the deal does not go with it: it keeps the
    customer the lead named and stops pointing at the lead. A lead with deals but
    no contact cannot be deleted, because its deals would lose their customer -
    that is refused in words rather than discovered as a null later.
"""

from typing import Iterable, List, Optional

from sqlalchemy.orm import Session

from app.core.errors import Refusal
from app.models.crm import Contact, Deal, Lead


def owner_contact_id(deal: Deal) -> Optional[int]:
    """The contact this deal is for, whichever way it is attached."""
    return deal.contact_id if deal.contact_id is not None else None


def resolve(db: Session, deals: Iterable[Deal]) -> List[Deal]:
    """
    Attach ``lead_name``, ``contact_id`` and ``contact_name`` to each deal.

    One query for the leads and one for the contacts, whatever the batch size.
    A deal with a stored contact does not read the lead for it: the row is the
    source, and a lead it no longer points at cannot change whose deal it is.
    """
    deals = list(deals)
    if not deals:
        return deals

    lead_ids = {deal.lead_id for deal in deals if deal.lead_id}
    lead_rows = (
        db.query(Lead.id, Lead.name, Lead.contact_id).filter(Lead.id.in_(lead_ids)).all()
        if lead_ids
        else []
    )
    lead_names = {row[0]: row[1] for row in lead_rows}
    lead_contact = {row[0]: row[2] for row in lead_rows}

    contact_ids = set()
    for deal in deals:
        if deal.contact_id is not None:
            contact_ids.add(deal.contact_id)
        elif deal.lead_id and lead_contact.get(deal.lead_id):
            contact_ids.add(lead_contact[deal.lead_id])

    contact_names = (
        dict(db.query(Contact.id, Contact.name).filter(Contact.id.in_(contact_ids)).all())
        if contact_ids
        else {}
    )

    for deal in deals:
        deal.lead_name = lead_names.get(deal.lead_id) if deal.lead_id else None
        linked = deal.contact_id
        if linked is None and deal.lead_id:
            linked = lead_contact.get(deal.lead_id)
        deal.contact_id = linked
        deal.contact_name = contact_names.get(linked) if linked else None
    return deals


def rehome_from_leads(db: Session, tenant_id: int, lead_ids: Iterable[int]) -> int:
    """
    Move the deals of these leads onto the contacts those leads named.

    Called before the leads are deleted. Answers how many deals were re-homed;
    raises Refusal naming the leads that cannot be deleted because they have
    deals and no contact to hand them to. Nothing is deleted by this function -
    the caller deletes, after it has committed to the answer.
    """
    ids = [lead_id for lead_id in lead_ids if lead_id]
    if not ids:
        return 0

    leads = db.query(Lead).filter(Lead.id.in_(ids), Lead.tenant_id == tenant_id).all()
    homeless = []
    moved = 0
    for lead in leads:
        deals = (
            db.query(Deal)
            .filter(Deal.tenant_id == tenant_id, Deal.lead_id == lead.id)
            .all()
        )
        if not deals:
            continue
        if not lead.contact_id:
            homeless.append((lead, len(deals)))
            continue
        for deal in deals:
            deal.contact_id = lead.contact_id
            deal.lead_id = None
            moved += 1

    if homeless:
        names = ", ".join(f"{lead.name} ({count})" for lead, count in homeless)
        raise Refusal(
            f"{names} has deals but no customer attached, so deleting the lead would "
            "leave those deals with nobody. Attach a customer to the lead first, or "
            "delete the deals."
        )

    if moved:
        db.flush()
    return moved
