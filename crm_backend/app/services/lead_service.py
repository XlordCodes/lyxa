# app/services/lead_service.py
"""
Module: Lead Service
Context: Pod B - Business Logic Layer.

Orchestrates the lifecycle of Leads, including creation, listing, and the critical
'promote_to_deal' workflow.
Uses dependency injection for Repositories and the Event Bus.

SECURITY CONTROLS:
- Duplicate email detection (prevents duplicate leads)
- Owner validation (ensures owner exists and belongs to tenant)
- State lock on converted leads (prevents editing immutable leads)
"""

from app.core.errors import Refusal
from app.services import deal_identity
from app.services.money import new_document_currency
import logging
from typing import List, Optional
from fastapi import HTTPException, status
from sqlalchemy import func, or_
from sqlalchemy.orm import Session
from sqlalchemy.exc import IntegrityError, SQLAlchemyError

# Import Event Bus Bridge
from app.core.event_bus import event_bus
from app.core.phones import phone_forms
from datetime import datetime

# Import Models, Schemas, and Events
from app.schemas.crm import LeadCreate
from app.services.lead_ownership import owner_for_new_lead, record_assignment
from app.models.crm import Lead, Deal
from app.models.auth import User
from app.events.crm_events import DealCreated

# Import Repositories
from app.repos.lead_repo import LeadRepo
from app.repos.deal_repo import DealRepo

# Import Audit Service (Phase 11)
from app.services.audit_service import AuditService

logger = logging.getLogger(__name__)

class LeadService:
    """
    Service class containing pure business logic for Leads.
    """
    def __init__(self, db: Session):
        """
        Initialize the service with a DB session.
        Instantiates required Repositories and AuditService immediately.
        
        Args:
            db (Session): The active SQLAlchemy session.
        """
        self.db = db
        self.lead_repo = LeadRepo(db)
        self.deal_repo = DealRepo(db)
        self.audit_service = AuditService(db)

    def create_lead(self, tenant_id: int, owner_id: int, data: LeadCreate) -> Lead:
        """
        Creates a new lead using the LeadRepo.
        
        SECURITY VALIDATIONS:
        1. Duplicate Email Check: Prevents creating leads with duplicate emails
        2. Owner Validation: Ensures owner exists and belongs to the tenant
        
        Args:
            tenant_id (int): The tenant context.
            owner_id (int): The user creating the lead.
            data (LeadCreate): Validated input data.
            
        Returns:
            Lead: The persisted lead object.
            
        Raises:
            HTTPException: 400 if validation fails
        """
        # =====================================================================
        # SECURITY VALIDATION 1: Duplicate Email Check
        # =====================================================================
        if data.email:
            existing_lead = (
                self.db.query(Lead)
                .filter(
                    Lead.tenant_id == tenant_id,
                    Lead.email == data.email
                )
                .first()
            )
            
            if existing_lead:
                logger.warning(
                    f"Duplicate lead creation attempt: email '{data.email}' "
                    f"already exists for tenant {tenant_id} (Lead ID: {existing_lead.id})"
                )
                raise HTTPException(
                    status_code=status.HTTP_400_BAD_REQUEST,
                    detail=f"Lead with email '{data.email}' already exists."
                )
        
        # =====================================================================
        # SECURITY VALIDATION 2: Owner Validation
        # =====================================================================
        owner = self.db.query(User).filter(User.id == owner_id).first()
        
        if not owner:
            logger.warning(
                f"Invalid owner_id {owner_id} - user does not exist"
            )
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="Invalid owner_id: User does not exist."
            )
        
        if owner.tenant_id != tenant_id:
            logger.warning(
                f"Cross-tenant lead assignment attempt: owner {owner_id} "
                f"(tenant {owner.tenant_id}) cannot own lead in tenant {tenant_id}"
            )
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="Invalid owner_id: User belongs to another tenant."
            )
        
        # A contact that is not in this workspace is the caller's mistake, and
        # the answer names it rather than blaming the database.
        self._assert_contact_in_workspace(tenant_id, getattr(data, "contact_id", None))

        # Who the lead belongs to, asked only after the requested owner has been
        # proved real and in this workspace. The order matters: rotating first
        # would quietly replace an owner the caller named - including an invalid
        # one - and turn a refusal into a successful write to somebody else.
        requested_owner = owner_id
        owner_id = owner_for_new_lead(self.db, tenant_id, creator_id=owner_id) or owner_id

        # All validations passed - create the lead
        lead = self.lead_repo.create(tenant_id, owner_id, data)

        # Why this lead is theirs, on the lead itself: a person who never chose
        # it should be able to read who decided rather than ask around.
        record_assignment(self.db, lead, automatic=owner_id != requested_owner)

        # Phase 11: Record audit trail for lead creation
        self.audit_service.log_event(
            actor_id=owner_id,
            entity="Lead",
            entity_id=lead.id,
            action="create",
            changes={"name": lead.name, "email": lead.email, "status": lead.status},
            tenant_id=tenant_id,
        )

        # Phase 12: Post to global activity feed
        self.audit_service.post_activity(
            user_id=owner_id,
            message=f"Created a new lead: {lead.name}",
            category="create",
        )

        self.db.commit()
        self.db.refresh(lead)
        return self._with_contact_names([lead])[0]

    def bulk_create_leads(
        self,
        tenant_id: int,
        owner_id: int,
        leads_data: List[LeadCreate],
        *,
        consent_basis: str,
        source_file: Optional[str] = None,
    ) -> dict:
        """
        Import leads, skipping the ones this workspace already has.

        It used to insert every row and announce "Imported N new leads", so the
        same file twice doubled the list and the message was true about rows
        inserted and misleading about what they meant. A lead is a duplicate of
        another in this workspace when its email or its phone matches, and both
        are compared in one query rather than one per row.

        Returns the counts, so the caller can say what actually happened.
        """
        if not leads_data:
            return {"created": 0, "duplicates": 0, "received": 0}

        emails = {lead.email.lower() for lead in leads_data if lead.email}
        # Canonical, so a row typed "09600000001" is the same lead as
        # "+919600000001" and the import does not add a second one.
        phones = {
            number
            for lead in leads_data
            if lead.phone
            for number in phone_forms(lead.phone)
        }

        existing = set()
        if emails or phones:
            conditions = []
            if emails:
                conditions.append(func.lower(Lead.email).in_(emails))
            if phones:
                conditions.append(Lead.phone.in_(phones))
            rows = (
                self.db.query(Lead.email, Lead.phone)
                .filter(Lead.tenant_id == tenant_id, or_(*conditions))
                .all()
            )
            for email, phone in rows:
                if email:
                    existing.add(("email", email.lower()))
                if phone:
                    for number in phone_forms(phone):
                        existing.add(("phone", number))

        seen = set()
        new_leads = []
        created_from = []
        duplicates = 0
        for lead in leads_data:
            keys = set()
            if lead.email:
                keys.add(("email", lead.email.lower()))
            if lead.phone:
                # The same canonical key the existing rows were indexed under,
                # so a duplicate written in another spelling is still seen.
                for number in phone_forms(lead.phone):
                    keys.add(("phone", number))
            if keys & existing or keys & seen:
                duplicates += 1
                continue
            seen |= keys
            created_from.append(lead)
            # Per row, not once for the batch: an import of five hundred
            # enquiries is five hundred leads nobody typed in, and putting them
            # all on the importer is the shape this slice exists to remove.
            row_owner = owner_for_new_lead(self.db, tenant_id, creator_id=None)
            new_leads.append(
                Lead(
                    tenant_id=tenant_id,
                    owner_id=row_owner,
                    name=lead.name,
                    email=lead.email,
                    phone=lead.phone,
                    contact_id=getattr(lead, "contact_id", None),
                    status="new",
                )
            )

        self.db.add_all(new_leads)
        # One provenance row per lead that is actually created, in the same
        # transaction: a row that exists without saying where it came from is the
        # state this work removes.
        if new_leads:
            self.db.flush()
            for created in new_leads:
                record_assignment(self.db, created, automatic=True)
            from app.models.lead_provenance import LeadProvenance

            for lead, source in zip(new_leads, created_from):
                self.db.add(
                    LeadProvenance(
                        tenant_id=tenant_id,
                        lead_id=lead.id,
                        source="csv_import",
                        source_file=(source_file or "")[:255] or None,
                        source_line=getattr(source, "source_line", None),
                        consent_basis=consent_basis,
                        imported_by=owner_id,
                    )
                )

        count = len(new_leads)
        # The activity entry joins the leads' transaction: it is added before the
        # single commit, so a failure in either half leaves nothing behind. The
        # route tells the caller "nothing was applied" when this raises, and that
        # sentence is only true while there is exactly one commit, at the end.
        message = f"Imported {count} lead(s) via CSV"
        if duplicates:
            message += f", skipped {duplicates} already in this workspace"
        self.audit_service.post_activity(
            user_id=owner_id,
            message=message,
            category="create",
        )
        self.db.commit()

        return {"created": count, "duplicates": duplicates, "received": len(leads_data)}

    def _assert_contact_in_workspace(self, tenant_id: int, contact_id) -> None:
        """A contact outside the workspace is a 400 that says which id."""
        if contact_id is None:
            return
        from app.models.crm import Contact

        exists = (
            self.db.query(Contact.id)
            .filter(Contact.id == contact_id, Contact.tenant_id == tenant_id)
            .first()
        )
        if not exists:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail=f"No contact with id {contact_id} in this workspace.",
            )

    def _with_contact_names(self, leads: List[Lead]) -> List[Lead]:
        """Attach each lead's contact name, when it has one."""
        from app.models.crm import Contact

        ids = {lead.contact_id for lead in leads if lead.contact_id}
        if not ids:
            return leads
        names = dict(self.db.query(Contact.id, Contact.name).filter(Contact.id.in_(ids)).all())
        for lead in leads:
            lead.contact_name = names.get(lead.contact_id)
        return leads

    def list_leads(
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
        Retrieves a paginated list of leads for the tenant.
        
        Args:
            tenant_id (int): The tenant context.
            limit (int): Max records to return.
            skip (int): Pagination offset.
            
        Returns:
            List[Lead]: A list of lead objects.
        """
        return self._with_contact_names(self.lead_repo.list_all(
            unowned=unowned,
            tenant_id=tenant_id,
            limit=limit,
            skip=skip,
            statuses=statuses,
            owner_id=owner_id,
            q=q,
            created_after=created_after
        ))
    
    def deal_for_lead(self, tenant_id: int, lead_id: int) -> int | None:
        """
        The deal a lead became, if it became one.

        The conversion writes two audit rows - the lead's and the deal's - and a
        timeline that only looks at the lead shows half of what the click did.
        """
        from app.models.crm import Deal

        row = (
            self.db.query(Deal.id)
            .filter(Deal.tenant_id == tenant_id, Deal.lead_id == lead_id)
            .order_by(Deal.id.desc())
            .first()
        )
        return row[0] if row else None

    def get_lead(self, tenant_id: int, lead_id: int) -> Lead:
        """
        Fetches one lead in the caller's workspace.

        Raises:
            HTTPException(404): If the lead does not exist in this workspace.
        """
        lead = self.lead_repo.get(lead_id, tenant_id)
        if not lead:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail="Lead not found"
            )
        return self._with_contact_names([lead])[0]

    def count_leads(
        self,
        tenant_id: int,
        statuses: Optional[List[str]] = None,
        owner_id: Optional[int] = None,
        created_after: Optional[datetime] = None,
        q: Optional[str] = None,
        unowned: bool = False,
    ) -> int:
        """Number of leads matching the same filters as ``list_leads``."""
        return self.lead_repo.count_all(
            unowned=unowned,
            tenant_id=tenant_id,
            statuses=statuses,
            owner_id=owner_id,
            created_after=created_after,
            q=q,
        )

    def update_lead(self, tenant_id: int, lead_id: int, updates: dict) -> Lead:
        """
        Updates a lead's details (name, email, status).
        
        SECURITY VALIDATION:
        - State Lock: Prevents editing converted leads (immutable)
        - Manual Conversion Bypass: Prevents patching status to 'converted' directly
        
        Args:
            tenant_id (int): Tenant context for isolation
            lead_id (int): ID of the lead to update
            updates (dict): Dictionary of fields to update
            
        Returns:
            Lead: Updated lead object
            
        Raises:
            HTTPException: 400 if lead is converted, if bypass attempted, or not found
        """
        # 1. Fetch the lead
        lead = self.lead_repo.get(lead_id, tenant_id)
        
        if not lead:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail="Lead not found"
            )
        
        # =====================================================================
        # SECURITY VALIDATION: State Lock on Converted Leads
        # =====================================================================
        # CRITICAL: Converted leads are immutable - they represent historical data
        # that has been promoted to a Deal. Allowing edits would break data integrity.
        if lead.status == "converted":
            logger.warning(
                f"Attempted edit of converted lead {lead_id} by tenant {tenant_id}"
            )
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="Cannot modify a converted lead. Converted leads are immutable."
            )

        # SECURITY VALIDATION: Prevent manual conversion bypass
        if updates.get("status") == "converted":
            logger.warning(f"Attempted to bypass conversion workflow for lead {lead_id}")
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="Leads cannot be manually patched to 'converted'. Use the /convert endpoint."
            )
        
        # 3. Validate a reassignment before applying it: the owner has to be a
        # member of this workspace, or a lead could be handed to another
        # tenant's user.
        new_owner_id = updates.get("owner_id")
        if new_owner_id is not None and new_owner_id != lead.owner_id:
            new_owner = self.db.query(User).filter(User.id == new_owner_id).first()
            if not new_owner or new_owner.tenant_id != tenant_id:
                raise HTTPException(
                    status_code=status.HTTP_400_BAD_REQUEST,
                    detail="Invalid owner_id: User does not belong to this workspace."
                )

        # A contact outside the workspace is refused before anything is written.
        if "contact_id" in updates:
            self._assert_contact_in_workspace(tenant_id, updates.get("contact_id"))

        # 4. Capture before-state for audit diff (Phase 11)
        # phone belongs here: it is the field a wrong number gets corrected in,
        # and leaving it out dropped the correction silently while the request
        # returned 200.
        allowed_fields = {'name', 'email', 'status', 'phone', 'owner_id', 'contact_id'}
        changes: dict = {}
        for key, value in updates.items():
            if key in allowed_fields:
                old_value = getattr(lead, key)
                if old_value != value:
                    changes[key] = {"old": old_value, "new": value}
                setattr(lead, key, value)

        # Phase 11: Record audit trail for lead update (only if fields actually changed)
        if changes:
            self.audit_service.log_event(
                actor_id=lead.owner_id,
                entity="Lead",
                entity_id=lead_id,
                action="update",
                changes=changes,
                tenant_id=tenant_id,
            )

            # Phase 12: Post to global activity feed
            self.audit_service.post_activity(
                user_id=lead.owner_id,
                message=f"Updated lead: {lead.name}",
                category="update",
            )

        self.db.commit()
        self.db.refresh(lead)
        
        logger.info(f"Updated lead {lead_id} for tenant {tenant_id}")
        return self._with_contact_names([lead])[0]
        
    def bulk_delete_leads(self, tenant_id: int, lead_ids: List[int]) -> int:
        """
        Deletes multiple leads for a tenant.
        """
        leads = self.db.query(Lead).filter(Lead.id.in_(lead_ids)).all()
        for lead in leads:
            if lead.tenant_id != tenant_id:
                logger.warning(f"Bulk Delete: Tenant {tenant_id} attempted to delete lead {lead.id} from tenant {lead.tenant_id}")
                raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="One or more leads do not belong to the tenant.")
        
        # A deal is a money record; a lead is where it came from. Deleting the
        # lead hands its deals to the customer the lead named rather than
        # deleting them or leaving them pointing at nothing. A lead with deals
        # and no customer is refused here, in words, before anything is deleted.
        deal_identity.rehome_from_leads(self.db, tenant_id, [lead.id for lead in leads])

        deleted_count = len(leads)
        for lead in leads:
            self.db.delete(lead)
        self.db.commit()
        return deleted_count

    def bulk_update_leads(self, tenant_id: int, lead_ids: List[int], updates: dict) -> List[Lead]:
        """
        Updates multiple leads for a tenant.
        """
        leads = self.db.query(Lead).filter(Lead.id.in_(lead_ids)).all()
        
        # Validation pass
        for lead in leads:
            if lead.tenant_id != tenant_id:
                raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="One or more leads do not belong to the tenant.")
            if lead.status == "converted":
                raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=f"Cannot modify converted lead {lead.id}.")
                
        if updates.get("status") == "converted":
            raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Cannot bulk update to converted.")

        allowed_fields = {'name', 'email', 'status', 'owner_id', 'phone'}
        for lead in leads:
            changes = {}
            for key, value in updates.items():
                if key in allowed_fields and value is not None:
                    old_value = getattr(lead, key)
                    if old_value != value:
                        changes[key] = {"old": old_value, "new": value}
                    setattr(lead, key, value)
            
            if changes:
                self.audit_service.log_event(
                    actor_id=lead.owner_id,
                    entity="Lead",
                    entity_id=lead.id,
                    action="update",
                    changes=changes,
                    tenant_id=tenant_id,
                )
                self.audit_service.post_activity(
                    user_id=lead.owner_id,
                    message=f"Updated lead in bulk: {lead.name}",
                    category="update",
                )

        self.db.commit()
        for lead in leads:
            self.db.refresh(lead)
        return leads

    def promote_to_deal(
        self, 
        tenant_id: int, 
        lead_id: int, 
        value_cents: int, 
        seller_id: Optional[int] = None
    ) -> Deal:
        """
        Atomic Workflow: Promote a Lead to a Deal.
        
        Business Rules:
        1. Lead must exist and belong to the tenant.
        2. Lead must not be already converted.
        3. Atomicity: DB Commit + Event Publication.
        
        Args:
            tenant_id (int): Context tenant.
            lead_id (int): ID of the lead to promote.
            value_cents (int): Value of the new deal.
            seller_id (Optional[int]): ID of the sales agent.
            
        Returns:
            Deal: The newly created deal.
            
        Raises:
            ValueError: If logic preconditions fail.
            SQLAlchemyError: If database persistence fails.
        """
        try:
            # 1. Fetch the lead and hold the row for the rest of the
            # transaction. The status check below is only a guarantee if nothing
            # can change the row between the check and the write, and two
            # conversions arriving together proved it could: both read "new",
            # both created a deal, and one lead ended up with two.
            lead = (
                self.db.query(Lead)
                .filter(Lead.id == lead_id, Lead.tenant_id == tenant_id)
                .with_for_update()
                .first()
            )
            if not lead:
                # 404, not the 400 the route turns ValueError into: a lead in
                # another workspace has to answer like one that never existed.
                raise HTTPException(
                    status_code=status.HTTP_404_NOT_FOUND,
                    detail="Lead not found",
                )

            # 2. Check Business Rule: Idempotency
            if lead.status == "converted":
                raise Refusal("Lead has already been converted")

            # 3. Create Deal (Write 1)
            # Note: Repo methods use 'flush' so we stay in the same transaction
            # The first stage on this workspace's board: converting a lead is a
            # deal arriving, and where it arrives is the board's first column, not
            # a word this service picked.
            from app.services import deal_stages

            first_stage = deal_stages.default_stage(self.db, tenant_id)
            deal = self.deal_repo.create(
                tenant_id=tenant_id,
                lead_id=lead.id,
                value_cents=value_cents,
                stage_id=first_stage.id if first_stage is not None else None,
                seller_id=seller_id,
                converted_from_lead=True,
            )

            # 4. Update Lead Status (Write 2)
            self.lead_repo.update_status(lead, "converted")
            
            # 5. Commit Transaction (Atomic DB Operation). The unique constraint
            # on deals.lead_id is what actually guarantees one deal per lead: if
            # another request got there first, this commit is refused and the
            # caller hears the same sentence the sequential path gives.
            try:
                self.db.commit()
            except IntegrityError:
                self.db.rollback()
                raise Refusal("Lead has already been converted")
            self.db.refresh(deal)
            
            # 6. Publish Domain Event (Fire-and-Forget)
            # Since this Service runs in a ThreadPool (Sync), we must dispatch
            # the event to the Main Asyncio Loop to allow background processing.
            # A deal carries no currency of its own: its amount is in the
            # workspace's currency, so that is the code the activity feed and
            # the audit row show beside it.
            from app.models.tenant import Tenant
            tenant = self.db.query(Tenant).filter(Tenant.id == tenant_id).first()

            event = DealCreated(
                tenant_id=tenant_id,
                deal_id=deal.id,
                lead_id=lead.id,
                value_cents=value_cents,
                currency=new_document_currency(self.db, tenant_id),
                seller_id=seller_id
            )
            
            event_bus.publish(event)

            # The converted deal is returned to the caller, so it names the lead
            # and the contact behind it rather than only ids.
            deal.lead_name = lead.name
            deal.contact_id = lead.contact_id
            if lead.contact_id:
                from app.models.crm import Contact

                contact = self.db.query(Contact.name).filter(Contact.id == lead.contact_id).first()
                deal.contact_name = contact[0] if contact else None
            return deal

        except SQLAlchemyError as e:
            # Rollback ensuring no partial data state (e.g. Deal created but Lead not updated).
            # The re-raise is right; doing it silently was not - the caller gets
            # a 500 and the log had nothing to say about why.
            self.db.rollback()
            logger.exception(
                "promote_to_deal failed",
                extra={"tenant_id": tenant_id, "lead_id": lead_id},
            )
            raise e