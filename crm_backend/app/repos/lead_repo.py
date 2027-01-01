# app/repos/lead_repo.py
"""
Module: Lead Repository
Context: Pod B - Data Access Layer

Handles database interactions for the Lead entity.
Enforces tenant isolation on all queries.
"""

from typing import List, Optional
from sqlalchemy.orm import Session
from sqlalchemy import desc, func, or_
from datetime import datetime

from app.models.crm import Lead
from app.schemas.crm import LeadCreate

class LeadRepo:
    def __init__(self, db: Session):
        self.db = db

    def create(self, tenant_id: int, owner_id: int, data: LeadCreate) -> Lead:
        """
        Persists a new lead in the database.
        """
        lead = Lead(
            tenant_id=tenant_id,
            owner_id=owner_id,
            name=data.name,
            email=data.email,
            # phone was validated by the schema and then dropped here, so a lead
            # created with a number came back without one and nothing said so.
            phone=data.phone,
            contact_id=getattr(data, "contact_id", None),
            status="new"
        )
        self.db.add(lead)
        # The service owns the transaction: it writes an audit row beside this
        # change and commits once. A commit here ends the transaction and the
        # row written after it is rolled back.
        self.db.flush()
        self.db.refresh(lead)
        return lead

    def get(self, lead_id: int, tenant_id: int) -> Optional[Lead]:
        """
        Retrieves a single lead by ID, strictly enforcing tenant ownership.
        """
        return self.db.query(Lead).filter(
            Lead.id == lead_id,
            Lead.tenant_id == tenant_id
        ).first()

    def list_all(
        self, 
        tenant_id: int, 
        limit: int = 100, 
        skip: int = 0,
        statuses: Optional[List[str]] = None,
        owner_id: Optional[int] = None,
        created_after: Optional[datetime] = None,
        q: Optional[str] = None,
        unowned: bool = False,
    ) -> List[Lead]:
        """
        Lists leads for a tenant, ordered by newest first.
        """
        query = self.db.query(Lead).filter(Lead.tenant_id == tenant_id)
        query = self._apply_search(query, q)
        
        if statuses:
            query = query.filter(Lead.status.in_(statuses))
        if owner_id is not None:
            query = query.filter(Lead.owner_id == owner_id)
        if unowned:
            # A lead nobody owns is a state, not a gap: it is what a form
            # submission leaves when auto-assign is off, and what any lead
            # becomes when its owner leaves the workspace.
            query = query.filter(Lead.owner_id.is_(None))
        if created_after:
            query = query.filter(Lead.created_at >= created_after)

        return (
            query
            .order_by(desc(Lead.created_at), Lead.id.asc())
            .offset(skip)
            .limit(limit)
            .all()
        )

    def count_all(
        self,
        tenant_id: int,
        statuses: Optional[List[str]] = None,
        owner_id: Optional[int] = None,
        created_after: Optional[datetime] = None,
        q: Optional[str] = None,
        unowned: bool = False,
    ) -> int:
        """Counts leads with the same filters as ``list_all``."""
        query = self.db.query(func.count(Lead.id)).filter(Lead.tenant_id == tenant_id)
        query = self._apply_search(query, q)

        if statuses:
            query = query.filter(Lead.status.in_(statuses))
        if owner_id is not None:
            query = query.filter(Lead.owner_id == owner_id)
        if unowned:
            query = query.filter(Lead.owner_id.is_(None))
        if created_after:
            query = query.filter(Lead.created_at >= created_after)

        return query.scalar() or 0

    @staticmethod
    def _apply_search(query, q: Optional[str]):
        """Name, email or phone, case-insensitively."""
        if not q:
            return query
        pattern = f"%{q.strip()}%"
        return query.filter(
            or_(Lead.name.ilike(pattern), Lead.email.ilike(pattern), Lead.phone.ilike(pattern))
        )

    def update_status(self, lead: Lead, new_status: str) -> Lead:
        """
        Updates the status of a lead instance.
        Note: The lead object must already be attached to the session.
        """
        lead.status = new_status
        # The service owns the transaction: it writes an audit row beside this
        # change and commits once. A commit here ends the transaction and the
        # row written after it is rolled back.
        self.db.flush()
        self.db.refresh(lead)
        return lead