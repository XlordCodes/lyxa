# tests/integration/test_the_worker_knows_its_events.py
"""
The worker can handle the events it is given.

Subscribers were registered in the API's startup hook, so a worker process had
an empty registry: it rebuilt no event, answered "Unknown event" for every one,
and reported success. A conversion done through a broker wrote no audit row, no
activity row, and a product below its reorder point told nobody - all of it
recorded as delivered.

This builds a worker-shaped process - a fresh interpreter that imports exactly
what the worker imports, and not the API - and asks it what it can handle. That
is the check that would have failed before the registry moved into a module both
sides import.
"""

import json
import os
import subprocess
import sys
from pathlib import Path

PROBE = """
import json
import app.core.celery_app as celery_module

# What Celery does when a worker starts: import everything in conf.imports.
celery_module.celery_app.loader.import_default_modules()

from app.core.event_bus import event_bus

print(json.dumps({
    "events": event_bus.registered_events(),
    "deal_handlers": len(event_bus.handlers_for("DealCreated")),
    "low_stock_handlers": len(event_bus.handlers_for("LowStockEvent")),
    "rebuilds_deal": event_bus.build_event(
        "DealCreated",
        {"tenant_id": 1, "deal_id": 2, "lead_id": 3, "value_cents": 100},
    ) is not None,
}))
"""


def _worker_says() -> dict:
    root = Path(__file__).resolve().parents[2]
    result = subprocess.run(
        [sys.executable, "-c", PROBE],
        cwd=root,
        capture_output=True,
        text=True,
        env=os.environ.copy(),
        timeout=120,
    )
    assert result.returncode == 0, result.stderr[-3000:]
    return json.loads(result.stdout.strip().splitlines()[-1])


def test_a_worker_process_knows_the_events_it_will_be_given():
    seen = _worker_says()

    assert seen["events"], (
        "a worker process registered no events at all, so every event it is "
        "handed is dropped as unknown"
    )
    assert seen["deal_handlers"] >= 1, f"no handler for DealCreated: {seen['events']}"
    assert seen["low_stock_handlers"] >= 1, f"no handler for LowStockEvent: {seen['events']}"
    assert seen["rebuilds_deal"], (
        "the worker cannot rebuild a DealCreated payload, so the handler never runs"
    )
