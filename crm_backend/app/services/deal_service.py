# app/services/deal_service.py
"""
Module: Deal Service
Context: Pod B - Module 1 (Business Logic)

Handles business logic for Deal management.
Wraps the DealRepo to provide a proper service layer for the API router.
"""

from typing import List, Optional
from sqlalchemy.orm import Session
from app.models.crm import Lead
from app.repos.deal_repo import DealRepo


class DealService:
    def __init__(self, db: Session):
        self.db = db
        self.repo = DealRepo(db)

    def _with_lead_names(self, deals: List) -> List:
        """
        Attach the lead's name and the contact behind it.

        The deal belongs to the lead, and the lead is what knows which contact
        it is, so the customer is read through it. A second link on the deal
        would let the two disagree about who the customer is.
        """
        ids = {deal.lead_id for deal in deals if deal.lead_id}
        if not ids:
            return deals
        rows = (
            self.db.query(Lead.id, Lead.name, Lead.contact_id)
            .filter(Lead.id.in_(ids))
            .all()
        )
        lead_names = {row[0]: row[1] for row in rows}
        contact_ids = {row[2] for row in rows if row[2]}
        contact_names = {}
        if contact_ids:
            from app.models.crm import Contact

            contact_names = dict(
                self.db.query(Contact.id, Contact.name)
                .filter(Contact.id.in_(contact_ids))
                .all()
            )
        for deal in deals:
            deal.lead_name = lead_names.get(deal.lead_id)
            linked = next((row[2] for row in rows if row[0] == deal.lead_id), None)
            deal.contact_id = linked
            deal.contact_name = contact_names.get(linked) if linked else None
        return deals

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

    def get_deal(self, tenant_id: int, deal_id: int):
        """
        Fetches a single deal by ID, scoped to tenant.
        """
        deal = self.repo.get(deal_id=deal_id, tenant_id=tenant_id)
        return self._with_lead_names([deal])[0] if deal else None

    def create_deal(self, tenant_id: int, schema, seller_id: int):
        """
        Opens a deal by hand. The lead has to be in this workspace: a deal
        pointing at somebody else's lead is a 404 waiting to happen.
        """
        lead = (
            self.db.query(Lead)
            .filter(Lead.id == schema.lead_id, Lead.tenant_id == tenant_id)
            .first()
        )
        if not lead:
            raise ValueError(f"No lead with id {schema.lead_id} in this workspace.")

        deal = self.repo.create(
            tenant_id=tenant_id,
            lead_id=schema.lead_id,
            value_cents=schema.value_cents,
            seller_id=schema.seller_id or seller_id,
            stage=schema.stage,
        )
        return self._with_lead_names([deal])[0]

    def update_deal(self, tenant_id: int, deal_id: int, schema):
        """
        Changes what was given and leaves the rest alone. Returns None when the
        deal is not in this workspace, so the route can say 404.
        """
        deal = self.repo.get(deal_id=deal_id, tenant_id=tenant_id)
        if not deal:
            return None
        updated = self.repo.update(
            deal,
            value_cents=schema.value_cents,
            stage=schema.stage,
            seller_id=schema.seller_id,
        )
        return self._with_lead_names([updated])[0]

    def delete_deal(self, tenant_id: int, deal_id: int) -> bool:
        """True when it was there and is now gone; False when it was never here."""
        deal = self.repo.get(deal_id=deal_id, tenant_id=tenant_id)
        if not deal:
            return False
        self.repo.delete(deal)
        return True
