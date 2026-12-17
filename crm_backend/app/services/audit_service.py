# app/services/audit_service.py
"""
Module: Audit Service
Context: Pod B - Module 3 (Business Logic)

Central service for recording system events.
Correctly maps 'actor_id' (User ID) to the AuditLog model.
"""

from app.core.errors import Refusal
from sqlalchemy import and_, func, or_
from sqlalchemy.orm import Session
from typing import Dict, Any, Optional

from app.models.audit import AuditLog, ActivityFeed
from app.repos.audit_repo import AuditRepo, ActivityRepo
from app.models.auth import User
from app.core.context import get_tenant_id

# Import context helpers
try:
    from app.core.context import get_request_id
except ImportError:
    def get_request_id(): return None

class AuditService:
    def __init__(self, db: Session):
        # We initialize Repos directly here to ensure they are available
        self.db = db
        self.audit_repo = AuditRepo(db)
        self.activity_repo = ActivityRepo(db)

    def list_logs(
        self,
        tenant_id: int,
        entity: str | None = None,
        actor_id: int | None = None,
        limit: int = 50,
        skip: int = 0
    ) -> list[AuditLog]:
        """
        Retrieves audit logs scoped to their own tenant.

        Filtered on the row's tenant_id, not on the actor's: a system action has
        no actor, and joining the user hid those rows from the workspace they
        belong to.

        actor_id narrows the list to one person's actions. It used to be accepted
        by the route and then dropped here, so asking "what did this person
        change" answered with everybody's rows.
        """
        return self.audit_repo.list_logs(
            tenant_id=tenant_id,
            entity=entity,
            actor_id=actor_id,
            limit=limit,
            skip=skip,
        )


    def get_smart_feed(
        self,
        tenant_id: int,
        current_user_id: int,
        limit: int = 20,
    ) -> list[ActivityFeed]:
        """
        Phase 12: Smart tenant-wide activity feed.

        Returns ALL events for the current user, plus only high-signal events
        (create, convert) for other team members within the same tenant.

        Args:
            tenant_id: Tenant scope for multi-tenancy enforcement.
            current_user_id: The logged-in user (all their events are shown).
            limit: Maximum number of records to return.
        """
        return self.activity_repo.get_smart_tenant_feed(
            tenant_id=tenant_id,
            current_user_id=current_user_id,
            limit=limit,
        )

    def log_event(
        self, 
        actor_id: Optional[int], 
        entity: str, 
        entity_id: int, 
        action: str, 
        changes: Dict[str, Any] = None,
        meta: Dict[str, Any] = None,
        tenant_id: Optional[int] = None
    ) -> AuditLog:
        """
        Records a compliance event.
        """
        final_meta = meta or {}
        
        # Auto-inject Trace ID
        trace_id = get_request_id()
        if trace_id:
            final_meta["trace_id"] = trace_id

        # --- CRITICAL MAPPING ---
        # The Model expects 'actor_id', NOT 'user_id'.
        # The email beside the actor is written now, at the time of the act. It
        # used to be copied across only when a member was removed, so every
        # live row carried an empty column that looked like data: a blank where
        # the trail is supposed to say who acted.
        actor_email = None
        if actor_id is not None:
            actor_email = (
                self.db.query(User.email).filter(User.id == actor_id).scalar()
            )

        log = AuditLog(
            tenant_id=tenant_id or 1,
            actor_id=actor_id,
            actor_email=actor_email,
            entity=entity,
            entity_id=entity_id,
            action=action,
            changes=changes or {},
            meta=final_meta
        )
        return self.audit_repo.add_log(log)

    def post_activity(self, user_id: int, message: str, category: str = "general") -> ActivityFeed:
        """
        Posts a user-facing activity message.

        The row carries its own tenant, taken from the user it belongs to. The
        feed has no policed parent to inherit from, so a row written without a
        tenant would either be invisible or, worse, land in whichever workspace
        the session happened to be on. The user's own workspace is the answer,
        with the request's tenant as a fallback for a user row that is gone.
        """
        tenant_id = (
            self.db.query(User.tenant_id).filter(User.id == user_id).scalar()
        )
        if tenant_id is None:
            tenant_id = get_tenant_id()
        if tenant_id is None:
            raise Refusal(
                f"Cannot post activity for user {user_id}: no workspace on the user "
                f"and none in the request context, so the row would belong to nobody."
            )

        feed = ActivityFeed(
            user_id=user_id,
            tenant_id=tenant_id,
            message=message,
            category=category
        )
        return self.activity_repo.add(feed)

    def get_lead_timeline(
        self,
        lead_id: int,
        tenant_id: int,
        limit: int = 50,
    ) -> list[AuditLog]:
        """
        Retrieves the audit log timeline for a specific Lead entity.

        Phase 11: Provides chronological history of all actions on a lead
        (create, update, convert) scoped by tenant isolation.

        Args:
            lead_id: The ID of the lead whose timeline is requested.
            tenant_id: Tenant context for multi-tenancy enforcement.
            limit: Maximum number of records to return.

        Returns:
            List of AuditLog entries for this lead, newest first.
        """
        # Every deal the lead became, not one id. A lead that was converted
        # twice by the race left two deals and one timeline that named only the
        # last, and a lead with a deal that was later deleted still has rows.
        from sqlalchemy import select

        from app.models.crm import Deal

        deal_ids = select(Deal.id).where(
            Deal.tenant_id == tenant_id, Deal.lead_id == lead_id
        )
        return (
            self.db.query(AuditLog)
            .filter(
                AuditLog.tenant_id == tenant_id,
                or_(
                    and_(AuditLog.entity == "Lead", AuditLog.entity_id == lead_id),
                    and_(
                        AuditLog.entity == "Deal",
                        or_(
                            AuditLog.entity_id.in_(deal_ids),
                            # Rows written before the meta existed, and rows
                            # whose deal has since been deleted, are found by
                            # the lead id the row carries.
                            func.json_extract_path_text(AuditLog.meta, "lead_id") == str(lead_id),
                        ),
                    ),
                ),
            )
            .order_by(AuditLog.id.desc())
            .limit(limit)
            .all()
        )
