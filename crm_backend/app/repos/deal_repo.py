# app/repos/deal_repo.py
"""
Module: Deal Repository
Context: Pod B - Data Access Layer.

Responsible for the persistence and retrieval of Deal entities.
Enforces tenant isolation on all database queries to prevent data leakage.
"""

from app.core.errors import Refusal
from typing import List, Optional
from sqlalchemy.orm import Session
from sqlalchemy import desc, func, or_

from app.models.crm import Deal, Lead
from app.services.money import new_document_currency
from app.models.auth import User

class DealRepo:
    """
    Repository for managing Deal entities.
    Abstracts raw DB operations from the Service layer.
    """
    def __init__(self, db: Session):
        """
        Initialize the repository with a database session.
        
        Args:
            db (Session): The active SQLAlchemy database session.
        """
        self.db = db

    def create(
        self,
        tenant_id: int,
        lead_id: Optional[int],
        value_cents: int,
        seller_id: Optional[int] = None,
        stage_id: Optional[int] = None,
        converted_from_lead: bool = False,
        contact_id: Optional[int] = None,
        expected_close_date=None,
        probability: Optional[int] = None,
        currency: Optional[str] = None,
    ) -> Deal:
        """
        Creates a new Deal record linked to a specific Lead.
        Validates that the seller belongs to the correct tenant.
        
        Args:
            tenant_id (int): The tenant context for this data.
            lead_id (int): The ID of the lead being converted.
            value_cents (int): The monetary value of the deal in cents.
            seller_id (Optional[int]): The ID of the user (salesperson) owning this deal.
            
        Returns:
            Deal: The newly created and persisted Deal object.
        """
        # Validate seller belongs to the correct tenant
        if seller_id is not None:
            seller = self.db.query(User).filter(User.id == seller_id).first()
            if not seller:
                raise Refusal("Invalid seller_id: User not found.")
            if seller.tenant_id != tenant_id:
                raise Refusal("Invalid seller_id: User belongs to another tenant.")

        deal = Deal(
            tenant_id=tenant_id,
            lead_id=lead_id,
            contact_id=contact_id,
            value_cents=value_cents,
            # One resolver answers this for every new document; a deal written
            # without a code is a value nobody can price later.
            currency=currency or new_document_currency(self.db, tenant_id),
            converted_from_lead=converted_from_lead,
            stage_id=stage_id,
            seller_id=seller_id,
            expected_close_date=expected_close_date,
            probability=probability,
        )
        self.db.add(deal)
        # The service owns the transaction: it has an audit row to write beside
        # this change, and a commit here would flush that row into a transaction
        # nothing ever commits.
        self.db.flush()
        return deal

    def get(self, deal_id: int, tenant_id: int) -> Optional[Deal]:
        """
        Retrieves a single deal by ID, strictly enforcing tenant ownership.
        
        Args:
            deal_id (int): The primary key of the deal.
            tenant_id (int): The tenant ID to filter by.
            
        Returns:
            Optional[Deal]: The deal object if found, otherwise None.
        """
        return self.db.query(Deal).filter(
            Deal.id == deal_id, 
            Deal.tenant_id == tenant_id
        ).first()

    @staticmethod
    def _apply_search(query, q):
        """A deal is found by the lead it belongs to: name, email or phone."""
        if not q:
            return query
        pattern = f"%{q.strip()}%"
        return query.join(Lead, Deal.lead_id == Lead.id).filter(
            or_(Lead.name.ilike(pattern), Lead.email.ilike(pattern), Lead.phone.ilike(pattern))
        )

    def _apply_scope(self, query, lead_id=None, contact_id=None):
        """
        Narrows to one lead, or to the deals of one contact.

        The contact is read through the lead, which is where the link lives, and
        both filters are applied on top of the tenant filter rather than instead
        of it: an id from another workspace narrows to nothing, it never widens.
        """
        if lead_id is not None:
            query = query.filter(Deal.lead_id == lead_id)
        if contact_id is not None:
            query = query.filter(
                Deal.lead_id.in_(
                    self.db.query(Lead.id).filter(
                        Lead.tenant_id == Deal.tenant_id, Lead.contact_id == contact_id
                    )
                )
            )
        return query

    def count_all(self, tenant_id: int, q=None, lead_id=None, contact_id=None) -> int:
        """Counts deals in a tenant."""
        query = self.db.query(func.count(Deal.id)).filter(Deal.tenant_id == tenant_id)
        query = self._apply_search(query, q)
        query = self._apply_scope(query, lead_id=lead_id, contact_id=contact_id)
        return query.scalar() or 0

    def sum_value(self, tenant_id: int, q=None, lead_id=None, contact_id=None) -> int:
        """
        The value of every deal the same filters match, not just one page.

        One query beside the count, sharing _apply_search and _apply_scope, so a
        total and a row count can never describe different sets.
        """
        query = self.db.query(func.coalesce(func.sum(Deal.value_cents), 0)).filter(
            Deal.tenant_id == tenant_id
        )
        query = self._apply_search(query, q)
        query = self._apply_scope(query, lead_id=lead_id, contact_id=contact_id)
        return int(query.scalar() or 0)

    def update(self, deal: Deal, **fields) -> Deal:
        """Applies the fields that were given and commits. Read back by the caller."""
        for name, value in fields.items():
            if value is not None:
                setattr(deal, name, value)
        # The service owns the transaction: it has an audit row to write beside
        # this change, and a commit here would flush that row into a transaction
        # nothing ever commits.
        self.db.flush()
        return deal

    def delete(self, deal: Deal) -> None:
        """Removes the row. The caller commits."""
        self.db.delete(deal)
        self.db.flush()

    def list_all(self, tenant_id: int, limit: int = 100, skip: int = 0, q=None,
                 lead_id=None, contact_id=None) -> List[Deal]:
        """
        Lists deals for a specific tenant, ordered by creation date (newest first).
        
        Args:
            tenant_id (int): The tenant ID to filter by.
            limit (int): Maximum number of records to return.
            skip (int): Number of records to skip (pagination).
            
        Returns:
            List[Deal]: A list of deal objects.
        """
        query = self.db.query(Deal).filter(Deal.tenant_id == tenant_id)
        query = self._apply_search(query, q)
        query = self._apply_scope(query, lead_id=lead_id, contact_id=contact_id)
        return (
            query
            .order_by(desc(Deal.created_at), Deal.id.asc())
            .offset(skip)
            .limit(limit)
            .all()
        )
