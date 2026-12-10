# app/core/event_bus.py
"""
Module: Event Bus
Context: Pod B - Module 7 (Async Workflows).

Domain events are dispatched through Celery, not through asyncio tasks in the
API process.

Why: the previous implementation scheduled each handler with
``asyncio.create_task`` on the main loop, so a deploy, a worker restart or a
crash between the response and the task silently dropped the work. Celery puts
the event in Redis first, so it survives a restart and is retried when a worker
is unavailable.

The bus keeps a registry from event name to event class and handler, which is
how the Celery task rebuilds the event on the other side. Publishing is now a
plain synchronous call, so services running in a thread pool no longer need the
main-loop bridge.
"""

import logging
from typing import Awaitable, Callable, Dict, List, Optional, Type, TypeVar

from pydantic import BaseModel

logger = logging.getLogger("EventBus")

# --- 1. Base Event Definition ---

class BaseEvent(BaseModel):
    """
    Base class for all Domain Events.
    Events are immutable data structures (Pydantic models).
    """
    pass

EventType = TypeVar("EventType", bound=BaseEvent)


# --- 2. The Event Bus ---

class EventBus:
    """
    Registry of domain events and their handlers, plus the Celery dispatch.

    Handlers stay plain async functions; the Celery task calls them.
    """

    def __init__(self):
        self._event_types: Dict[str, Type[BaseEvent]] = {}
        self._subscribers: Dict[str, List[Callable[[BaseEvent], Awaitable[None]]]] = {}

    def subscribe(self, event_type: Type[EventType], handler: Callable[[EventType], Awaitable[None]]):
        """
        Registers a function to handle a specific event type.
        """
        name = event_type.__name__
        self._event_types[name] = event_type
        self._subscribers.setdefault(name, []).append(handler)
        # Not every callable carries __name__ (functools.partial, mocks).
        logger.info(f"📡 Subscribed '{getattr(handler, '__name__', repr(handler))}' to '{name}'")

    def publish(self, event: BaseEvent) -> Optional[str]:
        """
        Queues the event for a Celery worker and returns immediately.

        Failure to reach the broker is logged, never raised: an event is a side
        effect and must not roll back the transaction that produced it.
        """
        name = type(event).__name__

        if name not in self._subscribers:
            logger.debug(f"Event '{name}' published but no subscribers found.")
            return None

        from app.tasks.event_tasks import process_domain_event

        try:
            process_domain_event.delay(name, event.model_dump(mode="json"))
        except Exception as exc:
            logger.error(f"❌ Could not queue event '{name}': {exc}")
            return None

        logger.info(f"📢 Queued event: {name}")
        return name

    # --- Lookups used by the worker task ---

    def build_event(self, name: str, payload: dict) -> Optional[BaseEvent]:
        event_type = self._event_types.get(name)
        if event_type is None:
            return None
        return event_type(**payload)

    def handlers_for(self, name: str) -> List[Callable[[BaseEvent], Awaitable[None]]]:
        return list(self._subscribers.get(name, []))

    def registered_events(self) -> List[str]:
        return sorted(self._subscribers)


# --- 3. Global Instance ---
event_bus = EventBus()
