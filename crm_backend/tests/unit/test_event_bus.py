# tests/unit/test_event_bus.py
"""
The event bus, checked from publishing to the subscriber running.

Publishing queues the event for a worker; the worker rebuilds it and calls every
handler. A test that stops at "the queue call was made with these arguments"
proves the bus can talk to Celery and nothing about whether an event ever
reaches the code that handles it, so these run the task as well: publish, take
what the broker was handed, run the real task function on it, and assert the
subscriber saw the event.

Only the broker is replaced. Everything between `publish` and the handler is the
code that runs in production.
"""

import asyncio

import pytest

from app.core.config import settings
from app.core.event_bus import EventBus, event_bus
from app.events.crm_events import DealCreated
from app.tasks.event_tasks import process_domain_event


class Broker:
    """Stands in for Celery's queue: it keeps what was published."""

    def __init__(self):
        self.messages = []

    def delay(self, name, payload):
        self.messages.append((name, payload))

    def drain(self):
        """Run the real task on everything published, the way a worker would."""
        results = []
        for name, payload in self.messages:
            results.append(process_domain_event.run(name, payload))
        self.messages.clear()
        return results


@pytest.fixture(autouse=True)
def broker_enabled(monkeypatch):
    """
    These tests cover the broker path.

    The bus delivers in this process unless a broker is configured, so without
    the flag the queue is never used and every assertion here would be about the
    inline path instead.
    """
    monkeypatch.setattr(settings, "EVENT_BUS_BROKER_ENABLED", True)


@pytest.fixture
def broker(monkeypatch):
    queue = Broker()
    monkeypatch.setattr("app.tasks.event_tasks.process_domain_event.delay", queue.delay)
    return queue


@pytest.fixture
def bus(monkeypatch):
    """
    The global registry, with its subscribers saved and put back.

    The worker rebuilds events through the module-level bus, so a private
    EventBus instance would test a registry nothing reads. What is swapped is
    only the subscriber list, so the code under test is the real one.
    """
    saved_subscribers = {name: list(handlers) for name, handlers in event_bus._subscribers.items()}
    saved_types = dict(event_bus._event_types)
    event_bus._subscribers.clear()
    event_bus._event_types.clear()
    yield event_bus
    event_bus._subscribers.clear()
    event_bus._subscribers.update(saved_subscribers)
    event_bus._event_types.clear()
    event_bus._event_types.update(saved_types)


def _bus_with(bus, handler):
    bus.subscribe(DealCreated, handler)
    return bus


def test_a_published_event_reaches_its_subscriber(bus, broker):
    seen = []

    async def handler(event):
        seen.append(event)

    _bus_with(bus, handler)
    bus.publish(DealCreated(tenant_id=1, deal_id=2, lead_id=3, value_cents=500))

    assert broker.messages, "the event was never queued"
    assert broker.drain() == [{"status": "ok", "event": "DealCreated", "handlers": 1}]

    assert len(seen) == 1
    # The handler receives the event rebuilt from the payload, not the object
    # that was published: the worker is a different process.
    assert isinstance(seen[0], DealCreated)
    assert seen[0].deal_id == 2
    assert seen[0].value_cents == 500


def test_an_event_nobody_listens_to_is_not_queued(bus, broker):

    assert bus.publish(DealCreated(tenant_id=1, deal_id=2, lead_id=3, value_cents=500)) is None
    assert broker.messages == []

    # And a worker handed an event name it has no type for says so rather than
    # failing: an old worker can meet an event from a newer deploy.
    assert process_domain_event.run(
        "DealCreated", {"tenant_id": 1, "deal_id": 2, "lead_id": 3, "value_cents": 500}
    ) == {"status": "ignored", "event": "DealCreated"}


def test_a_failing_handler_asks_the_worker_to_retry(bus, broker):
    attempts = []

    async def handler(event):
        attempts.append(event.deal_id)
        raise RuntimeError("downstream is down")

    _bus_with(bus, handler)
    bus.publish(DealCreated(tenant_id=1, deal_id=2, lead_id=3, value_cents=500))

    # The task raises Celery's Retry so the message is not lost. Without a
    # broker to retry into, Celery's task object surfaces it as the exception
    # it wrapped.
    with pytest.raises(Exception) as raised:
        process_domain_event.run(*broker.messages[0])

    assert "downstream is down" in str(raised.value)
    assert attempts == [2]


def test_a_broker_failure_does_not_raise(monkeypatch, bus):
    _bus_with(bus, lambda event: asyncio.sleep(0))

    def boom(*_args, **_kwargs):
        raise RuntimeError("broker down")

    monkeypatch.setattr("app.tasks.event_tasks.process_domain_event.delay", boom)

    # A side effect must never roll back the transaction that produced it, and a
    # broker that refuses is not a reason to lose the event: it is delivered in
    # this process instead, which is why publish reports the event it delivered.
    assert (
        bus.publish(DealCreated(tenant_id=1, deal_id=2, lead_id=3, value_cents=500))
        == "DealCreated"
    )


def test_build_event_reconstructs_the_model(bus):
    _bus_with(bus, lambda event: asyncio.sleep(0))
    event = bus.build_event(
        "DealCreated",
        {"tenant_id": 1, "deal_id": 2, "lead_id": 3, "value_cents": 500, "seller_id": None, "currency": "USD"},
    )
    assert isinstance(event, DealCreated)
    assert event.deal_id == 2
    assert bus.build_event("Nope", {}) is None


def test_a_broker_that_is_down_is_tried_once(bus, monkeypatch):
    """
    One attempt, then the event is delivered here.

    The fallback used to cost nineteen seconds: kombu's connection policy retried
    a hundred times at 0.2 s each before giving up, on every write, for every
    event. A fallback that slow is not a fallback.
    """
    attempts = []

    def refuse(*_args, **_kwargs):
        attempts.append(1)
        raise RuntimeError("connection refused")

    monkeypatch.setattr("app.tasks.event_tasks.process_domain_event.delay", refuse)
    seen = []

    async def handler(event):
        seen.append(event.deal_id)

    _bus_with(bus, handler)

    assert bus.publish(DealCreated(tenant_id=1, deal_id=7, lead_id=3, value_cents=500)) == "DealCreated"
    assert len(attempts) == 1, f"the broker was tried {len(attempts)} times"
    assert seen == [7], "the event was not delivered after the broker refused"


def test_the_publish_policy_does_not_retry():
    """The retry loop is a setting, not a habit: check the settings that decide it."""
    from app.core.celery_app import celery_app

    conf = celery_app.conf
    assert conf.task_publish_retry is False
    assert (conf.task_publish_retry_policy or {}).get("max_retries") == 0
    assert conf.broker_connection_max_retries == 0
    assert conf.broker_transport_options.get("socket_connect_timeout") == 1
    assert conf.broker_transport_options.get("max_retries") == 0


def test_a_publish_does_not_pay_for_a_result_nobody_reads():
    """
    No result backend, so ``apply_async`` has nothing to watch.

    A configured backend made every publish call ``on_task_call``, which opens a
    second Redis connection with its own retry policy: nineteen seconds when the
    store was unreachable, on a publish that could have failed in four
    milliseconds. Nothing in this product reads a task result.
    """
    from app.core.celery_app import celery_app

    assert celery_app.conf.task_ignore_result is True
    policy = celery_app.conf.result_backend_transport_options["retry_policy"]
    assert policy["max_retries"] == 0
    assert policy["interval_start"] == policy["interval_step"] == policy["interval_max"] == 0
