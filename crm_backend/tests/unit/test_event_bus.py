# tests/unit/test_event_bus.py
"""
The event bus now hands events to Celery instead of scheduling asyncio tasks in
the API process, so these check the queueing contract rather than a callback
firing in the same process.
"""

from unittest.mock import MagicMock

from app.core.event_bus import EventBus
from app.events.crm_events import DealCreated


def _bus_with_handler():
    bus = EventBus()
    handler = MagicMock()
    bus.subscribe(DealCreated, handler)
    return bus


def test_publish_queues_the_event_on_celery(monkeypatch):
    bus = _bus_with_handler()
    queued = MagicMock()
    monkeypatch.setattr("app.tasks.event_tasks.process_domain_event.delay", queued)

    event = DealCreated(tenant_id=1, deal_id=2, lead_id=3, value_cents=500)
    assert bus.publish(event) == "DealCreated"

    queued.assert_called_once_with(
        "DealCreated",
        {"tenant_id": 1, "deal_id": 2, "lead_id": 3, "value_cents": 500, "seller_id": None, "currency": "USD"},
    )


def test_publish_without_subscribers_queues_nothing(monkeypatch):
    bus = EventBus()
    queued = MagicMock()
    monkeypatch.setattr("app.tasks.event_tasks.process_domain_event.delay", queued)

    assert bus.publish(DealCreated(tenant_id=1, deal_id=2, lead_id=3, value_cents=500)) is None
    queued.assert_not_called()


def test_a_broker_failure_does_not_raise(monkeypatch):
    bus = _bus_with_handler()

    def boom(*_args, **_kwargs):
        raise RuntimeError("broker down")

    monkeypatch.setattr("app.tasks.event_tasks.process_domain_event.delay", boom)

    # A side effect must never roll back the transaction that produced it.
    assert bus.publish(DealCreated(tenant_id=1, deal_id=2, lead_id=3, value_cents=500)) is None


def test_build_event_reconstructs_the_model():
    bus = _bus_with_handler()
    event = bus.build_event(
        "DealCreated",
        {"tenant_id": 1, "deal_id": 2, "lead_id": 3, "value_cents": 500, "seller_id": None, "currency": "USD"},
    )
    assert isinstance(event, DealCreated)
    assert event.deal_id == 2
    assert bus.build_event("Nope", {}) is None
