# app/core/event_bus.py
"""
Module: Event Bus
Context: Pod B - Module 7 (Async Workflows).

A domain event is a fact that already happened. Publishing it runs the code that
reacts to it, and that code has to run somewhere that actually exists.

Why this is in-process by default: it used to publish everything through Celery,
and a deployment without a broker - which is every single-instance install and
was this product's own droplet - retried until it gave up, logged a line nobody
reads, dropped the event, and made the request wait nineteen seconds for the
privilege. A lead conversion returned 200 with no audit row and no activity row
behind it. The work is a few inserts; it does not need a queue, it needs to
happen.

So:

- No broker configured (``EVENT_BUS_BROKER_ENABLED`` off, the default): the
  handlers run here, synchronously, before the caller returns. The rows exist by
  the time the response does.
- A broker configured: the event is queued as before, for scale. If the queue
  cannot be reached, the event is delivered inline rather than dropped, so a
  broker outage costs latency, not records.
- A handler that raises is never swallowed. The caller sees
  ``EventDispatchError`` naming the event and the handler, because a subscriber
  that failed silently is the bug this module exists to end.
"""

import asyncio
import logging
import threading
from typing import Awaitable, Callable, Dict, List, Optional, Type, TypeVar

from pydantic import BaseModel

from app.core.config import settings

logger = logging.getLogger("EventBus")


class EventDispatchError(RuntimeError):
    """An event was published and could not be delivered to a handler."""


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
    Registry of domain events and their handlers, plus the dispatch.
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
        Deliver the event to its handlers and return its name.

        Synchronous by default and synchronous in the broker path too: the caller
        returns knowing the event was delivered, or with an exception saying it
        was not. There is no path here that drops an event and logs about it.
        """
        name = type(event).__name__

        if name not in self._subscribers:
            logger.debug(f"Event '{name}' published but no subscribers found.")
            return None

        if settings.EVENT_BUS_BROKER_ENABLED:
            if self._queue_for_worker(name, event):
                return name
            # _queue_for_worker already said which part refused and why. One line
            # per event, not two saying the same thing.

        self._run_handlers(name, event)
        return name

    # --- dispatch ---

    def _queue_for_worker(self, name: str, event: BaseEvent) -> bool:
        """Hand the event to Celery. True when it was accepted."""
        from app.tasks.event_tasks import process_domain_event

        try:
            process_domain_event.delay(name, event.model_dump(mode="json"))
        except Exception as exc:  # noqa: BLE001 - the caller decides what to do
            # Name the part that failed. "Could not queue event" over a result
            # store error sent us looking at the wrong component for an hour: the
            # queue was fine and a second connection to the result store was not.
            said = str(exc)
            if "result" in said.lower():
                logger.error(
                    "The broker did not take event '%s' because the result store "
                    "refused a connection (%s): %s. The event is delivered in this "
                    "process instead.",
                    name,
                    type(exc).__name__,
                    said,
                )
            else:
                logger.error(
                    "The broker did not take event '%s' (%s): %s. The event is "
                    "delivered in this process instead.",
                    name,
                    type(exc).__name__,
                    said,
                )
            return False
        logger.info(f"📢 Queued event: {name}")
        return True

    def _run_handlers(self, name: str, event: BaseEvent) -> None:
        """
        Run every handler for this event, here, and wait for it.

        A failure is raised rather than logged: the caller is a request that
        either wrote the record or did not, and it needs to know which.
        """
        for handler in list(self._subscribers.get(name, [])):
            handler_name = getattr(handler, "__name__", repr(handler))
            try:
                self._run(handler, event)
            except Exception as exc:  # noqa: BLE001 - re-raised with the event named
                logger.error(
                    "Handler '%s' failed for '%s': %s", handler_name, name, exc, exc_info=True
                )
                raise EventDispatchError(
                    f"The event '{name}' could not be delivered: its handler "
                    f"'{handler_name}' failed ({exc}). Nothing was left half-done silently."
                ) from exc

    @staticmethod
    def _run(handler: Callable[[BaseEvent], Awaitable[None]], event: BaseEvent) -> None:
        """
        Run one async handler to completion.

        Handlers are coroutines and publish() is called from sync service code,
        which may or may not already be inside a running loop (a route that calls
        a sync service runs it in a worker thread, with no loop of its own). So:
        no loop here, run it directly; a loop here, run it on a fresh loop in a
        thread and wait, because returning before the handler finished is exactly
        the fire-and-forget that dropped records.
        """
        try:
            asyncio.get_running_loop()
        except RuntimeError:
            asyncio.run(handler(event))
            return

        failure: list[BaseException] = []

        def target():
            try:
                asyncio.run(handler(event))
            except BaseException as exc:  # noqa: BLE001 - re-raised in the caller
                failure.append(exc)

        thread = threading.Thread(target=target, name="event-dispatch", daemon=False)
        thread.start()
        thread.join()
        if failure:
            raise failure[0]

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
