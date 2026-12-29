# app/services/deal_service.py
"""
Module: Deal Service
Context: Pod B - Module 1 (Business Logic)

Handles business logic for Deal management.
Wraps the DealRepo to provide a proper service layer for the API router.
"""

from datetime import datetime, timezone

from app.core.errors import Refusal

from app.services import deal_identity
from typing import List, Optional
from sqlalchemy.orm import Session
from app.models.crm import Contact, DealStage, Lead
from app.services import deal_stages
from app.repos.deal_repo import DealRepo


#: A deal in one of these is finished. Editing it is reopening it.
#: The stages are rows now (app/services/deal_stages.py). "Closed" and "open" are
#: flags on those rows rather than tuples here, because a workspace names its own
#: stages and a tuple in this module could only ever be right for one of them.


def _label(deal) -> str:
    """How a deal is named in a sentence: its id, which is what the product uses."""
    return f"#{deal.id}"


class DealService:
    def __init__(self, db: Session):
        self.db = db
        self.repo = DealRepo(db)

    def _stage_of(self, tenant_id: int, deal) -> Optional[DealStage]:
        """The stage row this deal is in, read within its own workspace."""
        if getattr(deal, "stage_id", None) is None:
            return None
        return (
            self.db.query(DealStage)
            .filter(DealStage.id == deal.stage_id, DealStage.tenant_id == tenant_id)
            .first()
        )

    def _stage_for_write(
        self, tenant_id: int, stage_id: Optional[int], name: Optional[str] = None
    ) -> DealStage:
        """
        The stage a write is asking for, or the one a new deal starts in.

        A stage from another workspace is refused rather than written: the id comes
        from the client, and a board that accepted a stranger's stage would show a
        column its owner cannot see. A caller that has no id can name the stage
        instead; both at once is an error, because there is no honest way to pick.
        """
        if stage_id is not None and name:
            raise Refusal(
                "Give the stage by id or by name, not both. One of them has to be "
                "the answer."
            )
        if name:
            named = deal_stages.stage_named(self.db, tenant_id, name)
            if named is None:
                known = ", ".join(stage.name for stage in deal_stages.stages_for(self.db, tenant_id))
                raise Refusal(f"This workspace has no stage called '{name}'. It has: {known}.")
            return named
        if stage_id is not None:
            stage = (
                self.db.query(DealStage)
                .filter(DealStage.id == stage_id, DealStage.tenant_id == tenant_id)
                .first()
            )
            if stage is None:
                raise Refusal(f"No stage with id {stage_id} in this workspace.")
            return stage
        stage = deal_stages.default_stage(self.db, tenant_id)
        if stage is None:
            raise Refusal(
                "This workspace has no stages yet, so a deal has nowhere to go. "
                "Add one on the board first."
            )
        return stage

    def _with_lead_names(self, deals: List) -> List:
        """
        Attach the lead's name and the customer behind the deal.

        One definition, in app/services/deal_identity.py: a deal belongs to a
        lead or to a contact, and every read - the list, the detail, the export,
        the forecast - has to agree about which. This method stays as the name
        the service already used so its callers do not each learn a new one.
        """
        return deal_identity.resolve(self.db, deals)

    def list_deals(self, tenant_id: int, skip: int = 0, limit: int = 100, q: str | None = None,
                   lead_id: int | None = None, contact_id: int | None = None) -> List:
        """
        Lists deals for a specific tenant with pagination.

        lead_id and contact_id narrow the list to one lead, or to the deals of
        one contact. The screen asks for these instead of filtering a page in
        the browser, which answers a workspace question with a page answer.
        """
        return self._with_lead_names(
            self.repo.list_all(
                tenant_id=tenant_id, skip=skip, limit=limit, q=q,
                lead_id=lead_id, contact_id=contact_id,
            )
        )

    def count_deals(self, tenant_id: int, q: str | None = None,
                    lead_id: int | None = None, contact_id: int | None = None) -> int:
        """Number of deals in the workspace, for the list's total."""
        return self.repo.count_all(
            tenant_id=tenant_id, q=q, lead_id=lead_id, contact_id=contact_id
        )

    def total_value(self, tenant_id: int, q: str | None = None,
                    lead_id: int | None = None, contact_id: int | None = None) -> int:
        """Value of every deal the list's filters match, in cents."""
        return self.repo.sum_value(
            tenant_id=tenant_id, q=q, lead_id=lead_id, contact_id=contact_id
        )


    def create_deal(self, tenant_id: int, schema, seller_id: int):
        """
        Opens a deal by hand, for a lead or for a customer with no lead.

        Whichever it is has to be in this workspace: a deal pointing at somebody
        else's lead or contact is a 404 waiting to happen. The schema has already
        refused a payload that names both or neither.

        The probability is stored here, once: the stage's suggestion when nobody
        said, the rep's own number when they did. Every screen and the forecast
        read the stored value - a screen that worked it out from the stage would
        be a second answer to the same question.
        """
        if schema.lead_id is not None:
            lead = (
                self.db.query(Lead)
                .filter(Lead.id == schema.lead_id, Lead.tenant_id == tenant_id)
                .first()
            )
            if not lead:
                raise Refusal(f"No lead with id {schema.lead_id} in this workspace.")
        else:
            contact = (
                self.db.query(Contact)
                .filter(Contact.id == schema.contact_id, Contact.tenant_id == tenant_id)
                .first()
            )
            if not contact:
                raise Refusal(f"No customer with id {schema.contact_id} in this workspace.")

        stage = self._stage_for_write(
            tenant_id, getattr(schema, "stage_id", None), getattr(schema, "stage", None)
        )
        probability = schema.probability
        if probability is None:
            probability = stage.probability if stage.probability is not None else 0

        deal = self.repo.create(
            tenant_id=tenant_id,
            lead_id=schema.lead_id,
            contact_id=schema.contact_id,
            value_cents=schema.value_cents,
            seller_id=schema.seller_id or seller_id,
            stage_id=stage.id,
            expected_close_date=schema.expected_close_date,
            probability=probability,
        )
        # The row goes in before the commit. It used to come after it, so a deal
        # created by hand wrote no Deal create row at all: the insert happened
        # after the commit and the request session rolled it back. A hand-made
        # deal was invisible in its lead's trail - the one place somebody looks.
        self._audit(
            tenant_id,
            deal,
            seller_id,
            "create",
            {},
            {
                "value_cents": deal.value_cents,
                "stage": stage.name,
                "seller_id": deal.seller_id,
                "lead_id": deal.lead_id,
                "contact_id": deal.contact_id,
                "expected_close_date": (
                    deal.expected_close_date.isoformat() if deal.expected_close_date else None
                ),
                "probability": deal.probability,
            },
        )
        self.db.commit()
        self.db.refresh(deal)
        return self._with_lead_names([deal])[0]

    def update_deal(self, tenant_id: int, deal_id: int, schema, actor_id=None):
        """
        Changes what was given and leaves the rest alone. Returns None when the
        deal is not in this workspace, so the route can say 404.

        A won or lost deal is finished. Changing its value or walking it back
        into the pipeline is not an edit, it is reopening a closed deal, and it
        has to be the action that says so rather than a patch that happens to
        change the stage. Both used to be accepted silently, which is how a won
        deal could be worth 99,999.99 by lunchtime with nothing in the trail.
        """
        deal = self.repo.get(deal_id=deal_id, tenant_id=tenant_id)
        if not deal:
            return None

        current = self._stage_of(tenant_id, deal)
        if current is not None and current.is_closed:
            raise Refusal(
                f"Deal {_label(deal)} is {current.name}, so it no longer changes. "
                "Reopen it first if the terms have to change."
            )

        # Closing is its own action (close_deal). A stage edit that lands on a closed
        # stage would end the deal without saying so - the trail would show a field
        # that moved, and nobody could tell a close from a tidy-up.
        new_stage = None
        if getattr(schema, "stage_id", None) is not None or getattr(schema, "stage", None):
            new_stage = self._stage_for_write(
                tenant_id, schema.stage_id, getattr(schema, "stage", None)
            )
            if new_stage.is_closed:
                raise Refusal(
                    f"Closing a deal is its own action: POST /v1/api/deals/{deal_id}/close. "
                    "A stage move is not a close."
                )

        before = {
            "value_cents": deal.value_cents,
            "stage": current.name if current else None,
            "seller_id": deal.seller_id,
        }
        updated = self.repo.update(
            deal,
            value_cents=schema.value_cents,
            stage_id=new_stage.id if new_stage is not None else None,
            seller_id=schema.seller_id,
            expected_close_date=schema.expected_close_date,
            probability=schema.probability,
            lost_reason=schema.lost_reason,
        )
        after_stage = self._stage_of(tenant_id, updated)
        after = {
            "value_cents": updated.value_cents,
            "stage": after_stage.name if after_stage else None,
            "seller_id": updated.seller_id,
        }
        self._audit(tenant_id, updated, actor_id, "update", before, after)
        self.db.commit()
        return self._with_lead_names([updated])[0]

    def reopen(
        self, tenant_id: int, deal_id: int, actor_id=None, stage_id: int = None, stage_name: str = None
    ):
        """
        Put a closed deal back in the pipeline, on purpose.

        This is the only way a won or lost deal changes again, and it is audited
        as its own action, so the trail says somebody reopened it rather than
        showing a value that quietly moved.

        With no stage named, the deal goes back where it was before it closed.
        That is not a guess: closing writes the stage it came from into the
        trail, so the answer is already recorded - and defaulting to a fixed
        stage instead would move a deal somebody closed by mistake out of the
        column it belonged in.
        """
        deal = self.repo.get(deal_id=deal_id, tenant_id=tenant_id)
        if not deal:
            return None
        current = self._stage_of(tenant_id, deal)
        if current is None or not current.is_closed:
            raise Refusal(
                f"Deal {_label(deal)} is {current.name if current else 'in no stage'}, "
                "so it is already open. Edit it, or move it to a stage on the board."
            )
        target = (
            self._stage_for_write(tenant_id, stage_id, stage_name)
            if (stage_id is not None or stage_name)
            else self._stage_before_close(tenant_id, deal.id)
        )
        if target is None or target.is_closed:
            raise Refusal(
                f"{target.name if target else 'That stage'} is a closed stage. "
                "Reopening means leaving one."
            )

        before = {"stage": current.name}
        updated = self.repo.update(deal, stage_id=target.id)
        # A reopened deal has not closed, so it carries no closing moment. Left
        # set, it would keep counting towards the period it was briefly won in.
        updated.closed_at = None
        self._audit(tenant_id, updated, actor_id, "reopen", before, {"stage": target.name})
        self.db.commit()
        return self._with_lead_names([updated])[0]

    def _stage_before_close(self, tenant_id: int, deal_id: int):
        """
        Where this deal was before it closed, from its own close row.

        Falls back to negotiation only when there is no close row to read - a
        deal closed before the trail recorded one - and says so by returning a
        stage that is open rather than by failing the reopen.
        """
        from app.models.audit import AuditLog

        row = (
            self.db.query(AuditLog)
            .filter(
                AuditLog.tenant_id == tenant_id,
                AuditLog.entity == "Deal",
                AuditLog.entity_id == deal_id,
                AuditLog.action == "close",
            )
            .order_by(AuditLog.created_at.desc(), AuditLog.id.desc())
            .first()
        )
        if row and isinstance(row.changes, dict):
            previous = (row.changes.get("stage") or {}).get("old")
            # Only a stage this workspace still has, and only an open one. A trail
            # naming "contacted" - a stage from before a rename, or one the
            # workspace has since deleted - cannot be reopened into, so the fallback
            # below answers instead of the reopen failing on a word.
            if previous:
                found = deal_stages.stage_named(self.db, tenant_id, previous)
                if found is not None and not found.is_closed:
                    return found
        # The first open stage on the board: where a new deal starts, which is the
        # only honest place to put one back when the trail cannot say where it was.
        for candidate in deal_stages.stages_for(self.db, tenant_id):
            if not candidate.is_closed:
                return candidate
        return None

    def close_deal(
        self, tenant_id: int, deal_id: int, actor_id=None, outcome: str = "won", lost_reason=None
    ):
        """
        End a deal, on purpose, and say what it was worth when it ended.

        Closing used to be a stage edit: the board dropped a card into Won and a
        field changed. That is fine as a gesture and wrong as a record - the
        trail said "update", and the value the deal closed at was only readable
        by comparing two rows. Closing now has its own name in the trail, its own
        row, and the value it closed at, the same way reopening does.
        """
        deal = self.repo.get(deal_id=deal_id, tenant_id=tenant_id)
        if not deal:
            return None
        current = self._stage_of(tenant_id, deal)
        if current is not None and current.is_closed:
            raise Refusal(
                f"Deal {_label(deal)} is already {current.name}. Reopening it is its "
                "own action, and so is closing it."
            )
        if outcome not in ("won", "lost"):
            raise Refusal(f"{outcome} is not a closing outcome. Closing means won or lost.")
        # The workspace's own stage for that outcome: the one it marked won, or the
        # first closed one it has. A workspace that renamed "won" to "Paid" closes
        # into Paid, because that is what its board says.
        target = None
        for candidate in deal_stages.stages_for(self.db, tenant_id):
            if outcome == "won" and candidate.is_won:
                target = candidate
                break
            if outcome == "lost" and candidate.is_closed and not candidate.is_won:
                target = candidate
                break
        if target is None:
            raise Refusal(
                f"This workspace has no {outcome} stage. Add one on the board first, "
                "so a closed deal has somewhere to sit."
            )

        before = {"stage": current.name if current else None, "value_cents": deal.value_cents}
        changes_extra = {}
        if outcome == "lost":
            # The schema refuses a lost close with no reason, so this is always
            # a sentence by the time it gets here. Stored on the row because a
            # reason nobody can read back is a question asked for nothing.
            reason = (lost_reason or "").strip()
            if not reason:
                raise Refusal("Say why the deal was lost - one line is enough.")
            updated = self.repo.update(
                deal,
                stage_id=target.id,
                lost_reason=reason,
                # When it closed, on the row. Without this the only record of the
                # moment was an audit row, so nothing could count what was won
                # inside a quarter - which is the number a target is measured in.
                closed_at=datetime.now(timezone.utc),
            )
            changes_extra["lost_reason"] = {"old": None, "new": reason}
        else:
            updated = self.repo.update(
                deal, stage_id=target.id, closed_at=datetime.now(timezone.utc)
            )
        self._audit(
            tenant_id,
            updated,
            actor_id,
            "close",
            before,
            {"stage": target.name, "value_cents": updated.value_cents},
            changes={
                **changes_extra,
                "stage": {"old": before["stage"], "new": target.name},
                # The amount the deal closed at, on the row, so the trail answers
                # "what did we win" without joining another table.
                "value_cents": {"old": before["value_cents"], "new": updated.value_cents},
            },
        )
        self.db.commit()
        return self._with_lead_names([updated])[0]

    def _audit(self, tenant_id, deal, actor_id, action, before, after, changes=None) -> None:
        """
        Write the deal's own row in the trail.

        The audit log had no Deal entity at all: a deal's history lived only on
        the lead that produced it, so a deal created by hand had none and a deal
        that changed had no record of what it changed from.
        """
        changed = changes
        if changed is None:
            changed = {
                field: {"old": before.get(field), "new": (after or {}).get(field)}
                for field in (after or {})
                if before.get(field) != (after or {}).get(field)
            }
        if action == "update" and not changed:
            return
        from app.services.audit_service import AuditService

        AuditService(self.db).log_event(
            actor_id=actor_id,
            entity="Deal",
            entity_id=deal.id,
            action=action,
            changes=changed or {"stage": {"old": before.get("stage"), "new": after.get("stage")}},
            # The lead this deal belongs to, on the row itself. The trail is
            # read through the lead, and a deleted deal's rows have to stay
            # findable after the deal they name is gone.
            meta={"lead_id": deal.lead_id},
            tenant_id=tenant_id,
        )

    def delete_deal(self, tenant_id: int, deal_id: int, actor_id: int | None = None) -> bool:
        """
        True when it was there and is now gone; False when it was never here.

        Two things this used to do wrong. It wrote no row at all, so a deal could
        disappear leaving nothing behind but the lead's convert row pointing at
        an id that no longer existed. And it never committed: the repo flushes
        and the caller is the service, so the delete was rolled back when the
        request's session closed. A deal that comes back after a reload is the
        same class of bug as an audit row that was never written.
        """
        deal = self.repo.get(deal_id=deal_id, tenant_id=tenant_id)
        if not deal:
            return False
        was = {
            "lead_id": deal.lead_id,
            "value_cents": deal.value_cents,
            "stage": (self._stage_of(tenant_id, deal).name if self._stage_of(tenant_id, deal) else None),
            "converted_from_lead": deal.converted_from_lead,
        }
        # The row is written before the delete, in the same transaction: the
        # trail says what was there and that it is gone, rather than the lead's
        # conversion pointing at nothing.
        self._audit(tenant_id, deal, actor_id, "delete", was, None, changes={"deleted": was})
        self.repo.delete(deal)
        self.db.commit()
        return True
