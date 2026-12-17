# app/subscribers/registry.py
"""
Module: Subscriber Registry
Context: One place that wires handlers to events, for every process

The handlers were registered in the API's startup hook and nowhere else. A
worker that loaded the Celery app therefore had an empty registry: it rebuilt
nothing, answered "Unknown event" for every event, and returned success, so a
conversion done with a broker configured wrote no audit row, no activity row,
and a product below its reorder point told nobody. Every one of those was
recorded as delivered.

So registration lives here, and this module is imported by both sides:

- the API, from app/main.py;
- the worker, through ``celery_app.conf.imports``, which Celery imports when it
  starts.

Importing it registers the subscribers, which is the point: a process that can
deliver an event cannot be started without the handlers, because there is no
other place that registers them and nothing to remember to call.
"""

import logging

from app.core.event_bus import event_bus

logger = logging.getLogger(__name__)

_registered = False


def register_all(bus=event_bus) -> None:
    """
    Wire every subscriber to the bus. Safe to call more than once.

    ``subscribe`` appends, so a second call would register each handler twice
    and run it twice per event. The flag is per process, which is the scope the
    bus itself has.
    """
    global _registered
    if _registered:
        return

    from app.subscribers.crm_subscribers import setup_crm_subscribers
    from app.subscribers.inventory_subscribers import setup_inventory_subscribers

    setup_crm_subscribers(bus)
    setup_inventory_subscribers(bus)
    _registered = True
    logger.info("Event subscribers registered: %s", ", ".join(bus.registered_events()))


# Importing this module is what registers them.
register_all()
