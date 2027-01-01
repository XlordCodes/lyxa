# app/services/lead_ownership.py
"""
Who owns a lead that nobody typed in.

One function, called by every path that creates a lead, because the bug this
replaces was a path that simply never asked: the public capture form wrote
`Lead(...)` by hand and the rotation never ran, so every enquiry from a form
arrived unowned while the workspace's setting said leads were being spread.

The rule, in one place:

* Auto-assign on: the rotation picks the next person, whatever the caller would
  have used. A lead from a form, an import or a person's own keyboard all go
  round the team.
* Auto-assign off: a lead with nobody behind it stays unowned, and a lead a
  person typed in stays with that person. Unowned is a real state - it is what a
  lead becomes when its owner leaves, and the leads list filters for it.

Nothing here chooses an owner: the caller owns the transaction. ``record_assignment``
is the one exception, and it writes a line on the lead afterwards saying who it
went to and when - because "why is this mine" is a question a person asks about
a lead they never chose, and the answer should be on the record rather than in
somebody's memory of a setting.
"""

from typing import Optional

from sqlalchemy.orm import Session

from app.services import round_robin


def owner_for_new_lead(
    db: Session, tenant_id: int, creator_id: Optional[int] = None
) -> Optional[int]:
    """
    The owner a new lead gets, or None when it is left unowned on purpose.

    ``creator_id`` is the person behind the lead when there is one - somebody
    typing it in. A capture form, an import row and a webhook have nobody, and
    pass None, which is what makes them unowned when the rotation is off.
    """
    assigned = round_robin.next_owner(db, tenant_id)
    if assigned is not None:
        return assigned
    return creator_id


def record_assignment(db: Session, lead, automatic: bool = True) -> None:
    """
    One line on the lead saying who it went to and when.

    Only for a lead that has an owner: an unowned lead is visible as unowned, and
    a line saying "assigned to nobody" would be noise on every form submission a
    workspace with the rotation off receives.

    Written on the lead's own timeline as a note, which is where a remark about a
    customer already lives. The caller commits.
    """
    if lead is None or lead.owner_id is None:
        return

    from datetime import datetime, timezone

    from app.models.activity import Activity
    from app.models.auth import User

    person = db.query(User).filter(User.id == lead.owner_id).first()
    who = (person.name or person.email) if person is not None else "somebody"
    how = "by round robin" if automatic else "by hand"
    db.add(
        Activity(
            tenant_id=lead.tenant_id,
            channel="note",
            direction="inbound",
            occurred_at=datetime.now(timezone.utc),
            body=f"Assigned to {who} {how}.",
            lead_id=lead.id,
        )
    )
