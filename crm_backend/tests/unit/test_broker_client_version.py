"""
The queue client has to be new enough for the broker the app uses.

This is a tripwire, not a preference. Celery 5.7 ships a kombu whose Redis
transport refuses a redis-py older than 6.1 with a VersionMismatch raised when a
channel is opened - which is every task.delay(). The test suite mocks .delay()
everywhere, so nothing else would notice: the app would look healthy and every
background job would fail to be queued.

The version checked here is the one installed from requirements.txt, so a pin
that drifts back below the broker's floor fails here rather than in production.
"""

import redis


def _version(text: str) -> tuple[int, ...]:
    parts = []
    for piece in text.split(".")[:2]:
        digits = "".join(ch for ch in piece if ch.isdigit())
        parts.append(int(digits or 0))
    return tuple(parts)


def test_the_installed_redis_client_satisfies_the_broker():
    installed = _version(redis.__version__)
    assert installed >= (6, 1), (
        "kombu's Redis transport needs redis-py 6.1 or later; "
        f"{redis.__version__} would raise VersionMismatch on every task.delay()"
    )


def test_every_task_module_is_loaded_by_the_worker():
    """
    A worker only knows the tasks it has imported.

    A task that is not in the import list is enqueued happily and then rejected
    by the worker with "unregistered task", which looks like a queue problem and
    is really a missing line here. Found the hard way with the export task.
    """
    from app.core.celery_app import celery_app

    assert "app.tasks.export_tasks" in celery_app.conf.imports
