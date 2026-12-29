# app/services/contact_service.py
"""
Module: Contact Service
Context: Pod A - CRM Core

Handles business logic for Contact management, including:
1. CRUD operations
2. Multi-tenant data isolation
3. Caching (Read-through / Write-invalidate)
"""

from app.core.errors import Refusal
import json
from typing import List, Optional, Any
from sqlalchemy import func, or_
from sqlalchemy.orm import Session
from sqlalchemy.exc import IntegrityError

from app.models.crm import Contact
from app.services.audit_service import AuditService
from app.models.auth import User
from app.schemas.crm import ContactCreate, ContactUpdate, ContactOut
from app.core.cache import get_cache, set_cache, invalidate_cache

class ContactService:
    def __init__(self, db: Session):
        self.db = db

    async def create_contact(self, tenant_id: int, owner_id: int, data: ContactCreate) -> Contact:
        """
        Creates a new contact and invalidates the list cache.
        Validates that the owner belongs to the requesting tenant.
        """
        # Validate owner belongs to the correct tenant
        owner = self.db.query(User).filter(User.id == owner_id).first()
        if not owner:
            raise Refusal("Invalid owner_id: User not found.")
        if owner.tenant_id != tenant_id:
            raise Refusal("Invalid owner_id: User belongs to another tenant.")

        db_contact = Contact(
            tenant_id=tenant_id,
            owner_id=owner_id,
            name=data.name,
            email=data.email,
            phone=data.phone,
            custom_fields=data.custom_fields,
            gstin=data.gstin,
            billing_state_code=data.billing_state_code,
            billing_address=data.billing_address,
            shipping_state_code=data.shipping_state_code,
            shipping_address=data.shipping_address,
            # Provenance is decided by the route that creates the record, never
            # by the request body: a caller can say what it knows, not where the
            # record came from.
            source="manual",
        )
        
        try:
            self.db.add(db_contact)
            # The trail covers what happened to the record, in the same
            # transaction that writes it: leads, tasks, invoices and inventory
            # all log here, and contacts did not, so the one table a sales
            # workspace lives in was the one an auditor could not read.
            self.db.flush()
            AuditService(self.db).log_event(
                actor_id=owner_id,
                entity="Contact",
                entity_id=db_contact.id,
                action="create",
                changes={
                    "name": db_contact.name,
                    "email": db_contact.email,
                    "phone": db_contact.phone,
                },
                tenant_id=tenant_id,
            )
            self.db.commit()
            self.db.refresh(db_contact)
            
            # Invalidate owner's contact list cache so the UI sees the new contact immediately
            await invalidate_cache(f"contacts:{tenant_id}:*")
            return db_contact
            
        except IntegrityError:
            self.db.rollback()
            raise self._duplicate_refusal(tenant_id, data.phone, data.email)

    def _duplicate_refusal(self, tenant_id: int, phone, email) -> Refusal:
        """
        Why the second record cannot be written, naming the first.

        "Contact with this phone or email already exists" leaves the person
        holding a form with no way to find the record they just collided with,
        and the collision is the whole point: this number is one customer and
        the workspace already has them. Say who, and on what number.
        """
        from app.core.phones import phone_forms

        if phone:
            existing = (
                self.db.query(Contact)
                .filter(
                    Contact.tenant_id == tenant_id,
                    Contact.phone.in_(phone_forms(phone)),
                )
                .order_by(Contact.id.asc())
                .first()
            )
            if existing is not None:
                return Refusal(
                    f"This workspace already has {existing.name} on {existing.phone}. "
                    "Open that contact rather than adding a second one for the same person."
                )
        if email:
            existing = (
                self.db.query(Contact)
                .filter(
                    Contact.tenant_id == tenant_id,
                    func.lower(Contact.email) == str(email).strip().lower(),
                )
                .first()
            )
            if existing is not None:
                return Refusal(
                    f"This workspace already has {existing.name} on {existing.email}. "
                    "Open that contact rather than adding a second one for the same person."
                )
        return Refusal("Contact with this phone or email already exists.")

    @staticmethod
    def _search_filter(q: Optional[str]):
        """Matches name, email, phone or the custom-field company, case-insensitively."""
        if not q:
            return None
        pattern = f"%{q.strip()}%"
        return or_(
            Contact.name.ilike(pattern),
            Contact.email.ilike(pattern),
            Contact.phone.ilike(pattern),
            Contact.custom_fields["company"].as_string().ilike(pattern),
        )

    async def count_contacts(
        self, tenant_id: int, q: Optional[str] = None, tag_id: Optional[int] = None
    ) -> int:
        """Number of contacts in the workspace, for the list's total."""
        query = self.db.query(func.count(Contact.id)).filter(
            Contact.tenant_id == tenant_id, Contact.deleted_at.is_(None)
        )
        search = self._search_filter(q)
        if search is not None:
            query = query.filter(search)
        if tag_id is not None:
            query = query.filter(self._tag_filter(tenant_id, tag_id))
        return query.scalar() or 0

    def _tag_filter(self, tenant_id: int, tag_id: int):
        """
        Only the contacts carrying one label.

        A subquery rather than a join: a contact carrying the label once is one
        row, and a join would let the same contact arrive twice if a second link
        ever existed. A label from another workspace matches nothing, which is the
        same answer as a label nobody uses.
        """
        from app.models.tag import TagLink

        return Contact.id.in_(
            self.db.query(TagLink.record_id).filter(
                TagLink.tenant_id == tenant_id,
                TagLink.entity == "contact",
                TagLink.tag_id == tag_id,
            )
        )

    # The columns a client may sort on. An allowlist, not a string handed to
    # getattr: a sort parameter that reaches the database unvetted is an
    # invitation to order by a column nobody meant to expose.
    SORTABLE = {
        "name": Contact.name,
        "email": Contact.email,
        "phone": Contact.phone,
        "created_at": Contact.created_at,
    }

    async def list_contacts(
        self,
        tenant_id: int,
        skip: int = 0,
        limit: int = 100,
        q: Optional[str] = None,
        sort: str = "created_at",
        order: str = "desc",
        tag_id: Optional[int] = None,
    ) -> List[ContactOut]:
        """
        Fetches the workspace's contacts with Read-Through Caching.

        Workspace-wide: every member of the workspace sees every contact.
        ``owner_id`` on a contact records who it is assigned to; it is not a
        visibility boundary, so a shared pipeline is not split into private
        lists. Tenant isolation is the boundary, via the tenant_id filter.
        """
        column = self.SORTABLE.get((sort or "").lower(), Contact.created_at)
        descending = (order or "desc").lower() != "asc"
        # The tag is part of the key: a cached page of "everyone" served to a
        # request for "everyone labelled Chennai" is the wrong list under the
        # right name.
        cache_key = f"contacts:{tenant_id}:{skip}:{limit}:{q or ''}:{sort}:{order}:{tag_id or ''}"
        
        # 1. Try Cache
        cached_data = await get_cache(cache_key)
        if cached_data:
            # Redis returns a JSON string (or list of dicts depending on implementation).
            # We must convert these raw dicts back into Pydantic models (ContactOut).
            if isinstance(cached_data, str):
                 cached_data = json.loads(cached_data)
            
            return [ContactOut.model_validate(item) for item in cached_data]

        # 2. Query DB
        # Live records only. A contact merged into another one is not a record a
        # person can act on any more, and a list that still showed it would send
        # somebody to the row the merge just folded away.
        contacts_query = self.db.query(Contact).filter(
            Contact.tenant_id == tenant_id, Contact.deleted_at.is_(None)
        )
        search = self._search_filter(q)
        if search is not None:
            contacts_query = contacts_query.filter(search)
        if tag_id is not None:
            contacts_query = contacts_query.filter(self._tag_filter(tenant_id, tag_id))
        contacts = (
            contacts_query
            # id breaks ties so a page boundary cannot show one row twice and
            # skip another, which a sort on a repeated value otherwise allows.
            .order_by(column.desc() if descending else column.asc(), Contact.id.asc())
            .offset(skip)
            .limit(limit)
            .all()
        )
        
        # 3. Set Cache
        # We must serialize the SQLAlchemy objects to JSON-compatible dicts
        serialized_contacts = [
            ContactOut.model_validate(c).model_dump(mode='json') 
            for c in contacts
        ]
        
        # Store in Redis (expires in 60 seconds to keep data relatively fresh)
        await set_cache(cache_key, serialized_contacts, expire=60)
        
        # Return the ORM objects (FastAPI will serialize them to JSON automatically)
        return contacts 

    async def get_contact(self, contact_id: int, tenant_id: int) -> Contact:
        """
        Fetches a single contact in the workspace.

        Scoped to the tenant, not to the contact's owner: any member of the
        workspace can open any of its contacts.
        """
        contact = self.db.query(Contact).filter(
            Contact.id == contact_id,
            Contact.tenant_id == tenant_id
        ).first()
        
        if not contact:
            # 404, not 400: a contact in another workspace and a contact that does
            # not exist are the same answer, so a stranger cannot learn which ids
            # are real by the status code.
            raise Refusal("Contact not found", status_code=404)
            
        return contact

    async def update_contact(
        self, contact_id: int, tenant_id: int, data: ContactUpdate, actor_id: Optional[int] = None
    ) -> Contact:
        """
        Updates a contact and invalidates the workspace's cached list.
        """
        # Fetch first so a contact from another workspace is a 404
        contact = await self.get_contact(contact_id, tenant_id)
        
        # Update fields dynamically. What changed is recorded before the write,
        # because afterwards there is nothing left to compare against.
        update_data = data.model_dump(exclude_unset=True)
        changes = {}
        for key, value in update_data.items():
            before = getattr(contact, key, None)
            if before != value:
                changes[key] = {"before": before, "after": value}
            setattr(contact, key, value)

        try:
            if changes:
                AuditService(self.db).log_event(
                    actor_id=actor_id,
                    entity="Contact",
                    entity_id=contact.id,
                    action="update",
                    changes=changes,
                    tenant_id=tenant_id,
                )
            self.db.commit()
            self.db.refresh(contact)
            
            # Invalidate the workspace's cached list so the change shows up
            await invalidate_cache(f"contacts:{tenant_id}:*")
            return contact
        except IntegrityError:
            self.db.rollback()
            raise self._duplicate_refusal(
                tenant_id, update_data.get("phone"), update_data.get("email")
            )

    async def delete_contact(self, contact_id: int, tenant_id: int, actor_id: Optional[int] = None):
        """
        Deletes a contact and invalidates the workspace's cached list.
        """
        contact = await self.get_contact(contact_id, tenant_id)

        # A lead may point at this contact. Clear those links in the same
        # transaction: the reference is NO ACTION, so deleting first would fail
        # and leave a lead pointing at a contact that is gone.
        from app.models.crm import Lead

        self.db.query(Lead).filter(
            Lead.contact_id == contact_id, Lead.tenant_id == tenant_id
        ).update({Lead.contact_id: None}, synchronize_session=False)

        # An invoice is a money record and outlives the customer. The row keeps
        # the name it was issued under, so the customer goes and the invoice
        # stays with that name on it; the reference is detached by the foreign
        # key (ON DELETE SET NULL, migration 0066). This used to be refused with
        # "Void or reassign them", which asked the person to invent a customer to
        # hold somebody else's history.
        from app.models.finance import Invoice

        invoices = (
            self.db.query(Invoice)
            .filter(Invoice.contact_id == contact_id, Invoice.tenant_id == tenant_id)
            .all()
        )
        for invoice in invoices:
            if not invoice.recipient_name:
                invoice.recipient_name = contact.name

        # The row goes; the trail keeps that it existed and what it was.
        AuditService(self.db).log_event(
            actor_id=actor_id,
            entity="Contact",
            entity_id=contact.id,
            action="delete",
            changes={"name": contact.name, "email": contact.email, "phone": contact.phone},
            tenant_id=tenant_id,
        )
        # A standing instruction to bill somebody who no longer exists would be
        # deleted with them, which stops the billing quietly. Say so instead: a
        # live schedule is a decision the person has to make.
        from app.models.recurring import InvoiceSchedule

        schedules = (
            self.db.query(InvoiceSchedule)
            .filter(
                InvoiceSchedule.contact_id == contact_id,
                InvoiceSchedule.tenant_id == tenant_id,
                InvoiceSchedule.status == "active",
            )
            .count()
        )
        if schedules:
            self.db.rollback()
            raise Refusal(
                f"This customer has {schedules} active invoice schedule"
                f"{'s' if schedules != 1 else ''}. End it before deleting the customer."
            )

        # A deal that belongs to this customer directly (no lead behind it) has
        # nowhere to go if the customer is deleted, and the foreign key would
        # refuse the delete with a 500 nobody can act on. Refused in words
        # instead, naming the count and the two ways forward - the same shape as
        # the invoice-schedule refusal above, and the mirror of the lead side:
        # there the deal keeps the customer, here the person has to say where
        # the deals belong.
        from app.models.crm import Deal

        deals = (
            self.db.query(Deal)
            .filter(Deal.contact_id == contact_id, Deal.tenant_id == tenant_id)
            .count()
        )
        if deals:
            self.db.rollback()
            raise Refusal(
                f"This customer has {deals} deal{'s' if deals != 1 else ''} in the "
                "pipeline. Point them at another customer, or delete them, before "
                "deleting the customer."
            )

        self.db.delete(contact)
        self.db.commit()
        
        # Invalidate cache
        await invalidate_cache(f"contacts:{tenant_id}:*")
