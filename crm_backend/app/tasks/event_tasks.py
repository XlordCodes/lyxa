# app/tasks/event_tasks.py
"""
Module: Domain Event Tasks
Context: Pod B - Module 7 (Async Workflows).

Runs the handlers registered on the event bus inside a Celery worker, so a
domain event survives an API restart instead of dying with the process.
"""

import asyncio
import logging

from app.core.celery_app import celery_app

logger = logging.getLogger("EventTasks")


@celery_app.task(name="process_domain_event", bind=True, max_retries=3, default_retry_delay=10)
def process_domain_event(self, event_name: str, payload: dict) -> dict:
    """
    Rebuild the event, then run every handler registered for it.

    Handlers are async, so each runs to completion on its own loop. A handler
    that raises is retried with Celery's backoff instead of being lost.
    """
    from app.core.event_bus import event_bus

    event = event_bus.build_event(event_name, payload)
    if event is None:
        logger.warning(f"Unknown event '{event_name}'. Nothing to do.")
        return {"status": "ignored", "event": event_name}

    handlers = event_bus.handlers_for(event_name)
    if not handlers:
        logger.debug(f"No handlers for '{event_name}'.")
        return {"status": "no_handlers", "event": event_name}

    for handler in handlers:
        try:
            asyncio.run(handler(event))
        except Exception as exc:
            handler_name = getattr(handler, "__name__", repr(handler))
            logger.error(f"❌ Handler '{handler_name}' failed for '{event_name}': {exc}", exc_info=True)
            raise self.retry(exc=exc)

    logger.info(f"✅ Handled event '{event_name}' with {len(handlers)} handler(s)")
    return {"status": "ok", "event": event_name, "handlers": len(handlers)}
