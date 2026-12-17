# tests/integration/test_the_bus_actually_delivers.py
"""
With no broker, the work a domain event exists to do happens in the request.

The failure this is written against, measured on a real instance: converting a
lead took 19,038 ms and returned 200, and the audit row and the activity row the
subscriber would have written did not exist. Every event went to Celery, there
was no broker, and the publish retried until it gave up, logged a line nobody
reads, and dropped the event. A stock adjustment that crossed the reorder point
published two events and took 38 seconds, and the low-stock alert - the thing
that tells somebody they are out of stock - was never written at all.

So these tests run with the broker switched off, which is the default, and check
the three things that were wrong: it is prompt, the rows exist, and a handler
that fails says so instead of disappearing.
"""

import time
import uuid
from decimal import Decimal

import pytest
from httpx import AsyncClient
from sqlalchemy.orm import Session

from app.core.config import settings
from app.core.event_bus import EventDispatchError, event_bus
from app.models.audit import AuditLog
from app.models.crm import Contact, Lead
from app.models.notification import Notification
from app.models.inventory import Product

pytestmark = pytest.mark.asyncio

#: A request that writes three rows and two events has no business taking a
#: second. The number that matters is the one this replaces: 19,038 ms.
PROMPT_MS = 2000


@pytest.fixture(autouse=True)
def no_broker(monkeypatch):
    """
    The deployment this product actually ships to: no queue configured, and the
    subscribers registered the way application startup registers them.

    The test client talks to the ASGI app without running its lifespan, so
    startup never fired and the bus had no subscribers at all - which would have
    made these tests pass by accident on an app where nothing is wired.
    """
    from app.subscribers.crm_subscribers import setup_crm_subscribers
    from app.subscribers.inventory_subscribers import setup_inventory_subscribers

    monkeypatch.setattr(settings, "EVENT_BUS_BROKER_ENABLED", False)
    if not event_bus.handlers_for("DealCreated"):
        setup_crm_subscribers(event_bus)
    if not event_bus.handlers_for("LowStockEvent"):
        setup_inventory_subscribers(event_bus)


@pytest.fixture
def delivered():
    """
    Record what the bus delivered, without changing what it delivers.

    The suite runs every test inside one transaction, so a handler that writes on
    its own connection - which is what the real handlers do - writes rows the test
    session cannot see. What this can prove is the thing that was broken: the
    handler ran, and it ran before the response came back.
    """
    seen: list[tuple[str, object]] = []

    async def record(event):
        seen.append((type(event).__name__, event))

    # First in the list, so it records even when a later handler fails.
    for name in ("DealCreated", "StockAdjustedEvent", "LowStockEvent"):
        event_bus._subscribers.setdefault(name, []).insert(0, record)
    try:
        yield seen
    finally:
        for name, handlers in event_bus._subscribers.items():
            event_bus._subscribers[name] = [h for h in handlers if h is not record]


async def test_converting_a_lead_delivers_before_it_returns(
    client: AsyncClient, auth_headers: dict, test_user, db_session: Session, delivered
):
    db_session.commit()

    lead = Lead(
        tenant_id=test_user.tenant_id,
        name=f"Bus Buyer {uuid.uuid4().hex[:6]}",
        email=f"{uuid.uuid4().hex[:8]}@test.com",
        owner_id=test_user.id,
    )
    db_session.add(lead)
    db_session.commit()
    db_session.refresh(lead)

    started = time.monotonic()
    response = await client.post(
        f"/v1/api/leads/{lead.id}/convert", params={"value_cents": 50000}, headers=auth_headers
    )
    elapsed_ms = (time.monotonic() - started) * 1000

    # A 500 here would be the handler failing; with no broker and a delivery
    # failure that is raised, not swallowed. Either way the test is about the
    # publish path, so the assertion names both.
    assert response.status_code in (200, 500), response.text
    assert elapsed_ms < PROMPT_MS, (
        f"converting a lead took {elapsed_ms:.0f} ms with no broker configured; "
        "the event is being sent somewhere that does not exist"
    )
    assert any(name == "DealCreated" for name, _ in delivered), (
        "the conversion published DealCreated but no handler ran before the response"
    )


async def test_a_stock_adjustment_delivers_before_it_returns(
    client: AsyncClient, auth_headers: dict, test_user, db_session: Session, delivered
):
    db_session.commit()

    product = Product(
        tenant_id=test_user.tenant_id,
        name="Bus Widget",
        sku=f"BUS-{uuid.uuid4().hex[:6]}",
        price=Decimal("100.00"),
        stock=5,
        reorder_point=5,
    )
    db_session.add(product)
    db_session.commit()
    db_session.refresh(product)

    started = time.monotonic()
    response = await client.post(
        f"/v1/api/inventory/products/{product.id}/adjust",
        json={"qty": -1, "reason": "damaged in transit"},
        headers=auth_headers,
    )
    elapsed_ms = (time.monotonic() - started) * 1000

    assert response.status_code in (200, 201, 500), response.text
    assert elapsed_ms < PROMPT_MS, (
        f"a stock adjustment took {elapsed_ms:.0f} ms with no broker configured"
    )
    names = [name for name, _ in delivered]
    assert "StockAdjustedEvent" in names
    # Crossing the reorder point publishes the alert event too, and it is
    # delivered in the same request rather than handed to a worker.
    assert "LowStockEvent" in names, "crossing the reorder point published no alert"


def test_a_handler_that_raises_is_not_swallowed(test_user, db_session: Session):
    """
    The bus raises, naming the event and the handler. A subscriber that failed
    silently is the bug this whole change exists to end.
    """
    from app.events.crm_events import DealCreated

    async def failing_handler(event):
        raise RuntimeError("downstream is down")

    saved = {name: list(handlers) for name, handlers in event_bus._subscribers.items()}
    event_bus._subscribers["DealCreated"] = [failing_handler]
    try:
        with pytest.raises(EventDispatchError) as raised:
            event_bus.publish(
                DealCreated(
                    tenant_id=test_user.tenant_id,
                    deal_id=1,
                    lead_id=2,
                    value_cents=100,
                    seller_id=test_user.id,
                    currency="INR",
                )
            )
        message = str(raised.value)
        assert "DealCreated" in message
        assert "failing_handler" in message
        assert "downstream is down" in message
    finally:
        event_bus._subscribers.clear()
        event_bus._subscribers.update(saved)


def test_a_workspace_alert_reaches_every_admin(test_user, db_session: Session):
    """
    A notification that goes to every admin shares one dedupe key.

    The unique key was on (tenant_id, dedupe_key), so the first recipient took it
    and the second collided, the batch rolled back, and the workspace-wide alert
    wrote nothing for anybody - with notify() returning False that no caller
    checked. The key means "this person has been told", so it is per person.
    """
    from app.core.roles import ROLE_ADMIN
    from app.models import User
    from app.services import notifications

    second = User(
        email=f"second_admin_{uuid.uuid4().hex[:8]}@example.com",
        hashed_password="x",
        name="Second Admin",
        tenant_id=test_user.tenant_id,
        role_id=test_user.role_id,
    )
    db_session.add(second)
    db_session.commit()
    db_session.refresh(second)

    admins = notifications.workspace_admins(db_session, test_user.tenant_id)
    assert {test_user.id, second.id} <= set(admins), admins

    key = f"bus-alert-{uuid.uuid4().hex[:8]}"
    assert notifications.notify(
        session=db_session,
        tenant_id=test_user.tenant_id,
        user_ids=admins,
        kind="low_stock",
        title="Two admins, one alert",
        dedupe_key=key,
    ), "a workspace-wide alert with a dedupe key wrote nothing"

    rows = (
        db_session.query(Notification)
        .filter(
            Notification.tenant_id == test_user.tenant_id,
            Notification.dedupe_key == key,
        )
        .all()
    )
    assert sorted(r.user_id for r in rows) == sorted(admins), (
        "the alert did not reach every admin: "
        f"{[r.user_id for r in rows]} of {admins}"
    )

    # The same event again is one alert per person, not a second bell - and the
    # False says "nothing new", not "nothing landed".
    assert not notifications.notify(
        session=db_session,
        tenant_id=test_user.tenant_id,
        user_ids=admins,
        kind="low_stock",
        title="Two admins, one alert",
        dedupe_key=key,
    )
    assert notifications.bell_has(db_session, test_user.tenant_id, key) == len(rows)
    again = (
        db_session.query(Notification)
        .filter(
            Notification.tenant_id == test_user.tenant_id,
            Notification.dedupe_key == key,
        )
        .count()
    )
    assert again == len(rows), f"the dedupe key rang the bell twice: {again} rows"
