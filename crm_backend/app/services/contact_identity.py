# app/services/contact_identity.py
"""
Who a phone number is, in this workspace.

A thread is keyed on the number the customer wrote from. A contact is keyed on
the number somebody typed. Those are the same person written two ways: one
arrives with a country code and one was saved without, or the other way round,
or with spaces, or with a leading zero. Every screen that shows a thread and
every screen that shows a contact therefore needs the same answer to "is this
the same number", and the answer already exists: ``phone_forms`` writes down
every spelling the door may have stored, and ``normalise_phone`` says which
spelling they all mean.

This is the one place that asks the question of a page of numbers at once, so a
list of fifty threads costs one query rather than fifty, and two lists cannot
disagree about who a number is.
"""

from typing import Iterable, Optional

from sqlalchemy.orm import Session

from app.core.phones import normalise_phone, phone_forms
from app.models.crm import Contact


def identities_for(
    db: Session, tenant_id: int, numbers: Iterable[Optional[str]]
) -> dict[str, tuple[int, str]]:
    """
    Every number in the list that belongs to a contact here, keyed canonically.

    A number that belongs to nobody is absent rather than mapped to a blank,
    because "no contact" and "a contact with no name" are different facts and
    only one of them is worth offering to add.
    """
    numbers = [number for number in numbers if number]
    if not numbers:
        return {}

    forms: set[str] = set()
    for number in numbers:
        forms |= phone_forms(number)
    if not forms:
        return {}

    rows = (
        db.query(Contact.id, Contact.name, Contact.phone)
        .filter(Contact.tenant_id == tenant_id, Contact.phone.in_(forms))
        .order_by(Contact.id.asc())
        .all()
    )

    identities: dict[str, tuple[int, str]] = {}
    for contact_id, name, phone in rows:
        key = normalise_phone(phone)
        # The oldest contact wins a shared number, which is the same rule the
        # consent lookup uses. Two records for one number is a mess somebody has
        # to clean up; picking the newer one would move the name under a thread
        # every time they save.
        if key and key not in identities:
            identities[key] = (contact_id, name or "")
    return identities


def identity_of(
    identities: dict[str, tuple[int, str]], number: Optional[str]
) -> Optional[tuple[int, str]]:
    """The contact behind one number, or None when nobody here owns it."""
    key = normalise_phone(number) if number else None
    if not key:
        return None
    return identities.get(key)
