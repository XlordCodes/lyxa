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

Nothing here writes a row or commits: the caller owns the transaction, and this
only answers the question.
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
