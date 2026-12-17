# app/subscribers/inventory_subscribers.py
"""
Module: Inventory Subscribers
Context: Pod B - Module 7 (Async Workflows)

Contains the event handlers for Inventory-related events.
These functions run asynchronously in the background.
"""

import logging
import asyncio
from app.core.event_bus import EventBus
from app.events.inventory_events import LowStockEvent, StockAdjustedEvent

# Setup Logging
logger = logging.getLogger("InventorySubscribers")

async def handle_low_stock(event: LowStockEvent):
    """
    Tell somebody that a product has dropped to its reorder point.

    This used to log a warning and nothing else, and behind a broker that was not
    there the event never even arrived - so the alert that would say "you are out
    of stock" existed only as a line in a log file nobody reads. It is now a
    notification row on the bell, written in the request that caused it, for every
    admin of the workspace.
    """
    from app.database import worker_session
    from app.services import notifications

    db = worker_session()
    try:
        admins = notifications.workspace_admins(db, event.tenant_id)
        if not admins:
            logger.warning(
                "Low stock on %s (SKU %s) but the workspace has no admin to tell.",
                event.product_name,
                event.sku,
            )
            return
        written = notifications.notify(
            session=db,
            tenant_id=event.tenant_id,
            user_ids=admins,
            kind="low_stock",
            title=f"{event.product_name} is at its reorder point",
            body=(
                f"SKU {event.sku} has {event.current_stock} left and its reorder point "
                f"is {event.reorder_point}."
            ),
            link="/inventory",
            # One alert per product per stock level: a second adjustment that
            # lands on the same level is the same fact, not a new one.
            dedupe_key=f"low_stock:{event.tenant_id}:{event.sku}:{event.current_stock}",
        )
        if not written and not notifications.bell_has(
            db, event.tenant_id, f"low_stock:{event.tenant_id}:{event.sku}:{event.current_stock}"
        ):
            # notify() never raises. False means nothing new was written, which
            # is either "this person was already told" or "the write failed" -
            # so ask the bell which one before failing the adjustment.
            raise RuntimeError(
                f"Low stock on {event.sku} could not be written to the bell for "
                f"tenant {event.tenant_id}."
            )
        logger.warning(
            "LOW STOCK: '%s' (SKU: %s) has dropped to %s, reorder point %s.",
            event.product_name,
            event.sku,
            event.current_stock,
            event.reorder_point,
        )
    finally:
        db.close()

async def handle_stock_adjusted(event: StockAdjustedEvent):
    """
    Handler for StockAdjustedEvent.
    Useful for real-time dashboards or external syncs.
    """
    logger.info(
        f"📦 [TRACE] Stock Update: {event.sku} changed by {event.qty_change:+d}. "
        f"New Level: {event.new_stock}. Reason: {event.reason}"
    )

def setup_inventory_subscribers(bus: EventBus):
    """
    Registration function to wire events to handlers.
    Called during application startup.
    """
    bus.subscribe(LowStockEvent, handle_low_stock)
    bus.subscribe(StockAdjustedEvent, handle_stock_adjusted)