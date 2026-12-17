# app/subscribers/crm_subscribers.py
"""
Module: CRM Subscribers
Context: Pod B - Module 7 (Async Workflows) / Phase 11

Contains event handlers for CRM-related domain events.
Listens for DealCreated events and records audit trail entries
for the lead-to-deal conversion workflow.
"""

import logging
from app.core.event_bus import EventBus
from app.events.crm_events import DealCreated
from app.database import worker_session
from app.services.audit_service import AuditService

# Setup Logging
logger = logging.getLogger("CRMSubscribers")


async def handle_deal_created(event: DealCreated) -> None:
    """
    Handler for DealCreated events.

    Records an audit log entry when a lead is converted to a deal.
    Uses its own DB session since this runs asynchronously outside
    the original request lifecycle.
    """
    db = worker_session()
    try:
        audit_service = AuditService(db)

        audit_service.log_event(
            actor_id=event.seller_id,
            entity="Lead",
            entity_id=event.lead_id,
            action="convert",
            changes={
                "deal_id": event.deal_id,
                "value_cents": event.value_cents,
                "currency": event.currency,
            },
            tenant_id=event.tenant_id,
        )

        # The deal gets its own row. The conversion used to be recorded only on
        # the lead, so the deal it produced had no history of its own and could
        # be rewritten later with nothing to compare against.
        audit_service.log_event(
            actor_id=event.seller_id,
            entity="Deal",
            entity_id=event.deal_id,
            action="create",
            changes={
                "lead_id": {"old": None, "new": event.lead_id},
                "value_cents": {"old": None, "new": event.value_cents},
                "currency": {"old": None, "new": event.currency},
                # Zero is a real price (free work) and also what a lead
                # converted before anyone priced it carries, and the row said
                # the same thing for both. This says which one it was.
                "value_set": {"old": None, "new": bool(event.value_cents)},
            },
            # The lead on the row itself, so this deal's history stays findable
            # in the lead's trail after the deal is deleted.
            meta={"lead_id": event.lead_id},
            tenant_id=event.tenant_id,
        )

        # Phase 12: Post to global activity feed
        # The currency is the workspace's, carried on the event. It used to be
        # a dollar sign typed into the string, which put a $ in front of a
        # rupee amount in the feed. A code is printed rather than a symbol
        # because this process has no symbol table to look one up in.
        if event.seller_id:
            code = (event.currency or "USD").upper()
            # "valued at 0.00 INR" is a statement about money that nobody made:
            # a lead converted before it was priced is the common case, and the
            # feed said it was worth nothing.
            if event.value_cents:
                value_line = f"valued at {event.value_cents / 100:,.2f} {code}"
            else:
                value_line = "with no value set yet"
            audit_service.post_activity(
                user_id=event.seller_id,
                message=f"Converted lead to deal {value_line}",
                category="convert",
            )

        db.commit()
        logger.info(
            f"📝 [AUDIT] Lead {event.lead_id} converted to Deal {event.deal_id} "
            f"(value: {event.value_cents} {event.currency})"
        )

    except Exception:
        # The bus raises this to the caller. Swallowing it here is what made a
        # conversion succeed with no record behind it: the handler knew it had
        # failed, and told nobody.
        db.rollback()
        logger.error("Failed to write the audit log for DealCreated", exc_info=True)
        raise
    finally:
        db.close()


def setup_crm_subscribers(bus: EventBus) -> None:
    """
    Registration function to wire CRM events to handlers.
    Called during application startup in main.py.
    """
    bus.subscribe(DealCreated, handle_deal_created)
