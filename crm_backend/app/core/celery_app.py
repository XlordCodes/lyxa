"""
The Celery app: the broker connection, the worker's limits, and the beat schedule.

Almost everything configured here is a time limit, a retry policy or a schedule,
and most of the retry policies are deliberately zero. A publish made from a
request has to decide quickly that the broker is not there and fall back to
delivering the event in process; a retry loop would hold the request while it
found out, which is a request paying for an outage it could have worked around.
"""

# app/core/celery_app.py
import os
from celery import Celery
from app.core.config import settings
from urllib.parse import quote

# Construct Redis URL from settings
def _redis_url() -> str:
    """
    The broker URL, carrying the same credentials the cache uses.

    Built here rather than pasted as a URL in settings so a password with a
    character that means something in a URL cannot break the connection, and so
    the broker and the cache cannot disagree about whether TLS is on.
    """
    scheme = "rediss" if settings.REDIS_SSL else "redis"
    auth = ""
    if settings.REDIS_PASSWORD:
        auth = f":{quote(settings.REDIS_PASSWORD, safe='')}@"
    return f"{scheme}://{auth}{settings.REDIS_HOST}:{settings.REDIS_PORT}/{settings.REDIS_DB}"


REDIS_URL = _redis_url()

# 1. Initialize Celery
#: No result backend. Nothing in this product reads a task result: the domain
#: events are fire-and-forget, and a worker's retry does not need one either.
#: It was configured anyway, and it cost every publish nineteen seconds when the
#: store was unreachable - ``apply_async`` calls the result backend's
#: ``on_task_call``, which opens a second Redis connection with its own retry
#: policy that the broker settings never reach. A publish must not pay for a
#: result nobody reads, so there is nothing here to pay for.
celery_app = Celery("worker", broker=REDIS_URL)

# 2. Configuration
celery_app.conf.update(
    task_serializer="json",
    accept_content=["json"],
    # These tasks write no results, but a deployment can still point Celery at a
    # result store through CELERY_RESULT_BACKEND, and then every publish pays for
    # a second Redis connection to watch a result nobody reads. The broker
    # settings never reach that connection, so its own retry policy is zeroed
    # here: it either connects now or the publish does not wait for it. That was
    # nineteen seconds of a request, for a result that is never read.
    task_ignore_result=True,
    result_backend_transport_options={
        "retry_policy": {
            "max_retries": 0,
            "interval_start": 0,
            "interval_step": 0,
            "interval_max": 0,
        }
    },
    timezone="UTC",
    enable_utc=True,
    broker_connection_retry_on_startup=True,
    # A provider that never answers used to hold a worker until the process was
    # restarted: no time limit was set, and tasks were acknowledged before they
    # ran, so a killed worker lost the job silently. Now a task is stopped at
    # five minutes and killed at six, and it is acknowledged only after it
    # finishes, so a crash puts it back on the queue.
    task_soft_time_limit=300,
    task_time_limit=360,
    task_acks_late=True,
    # Acks late alone puts a killed worker's message back only when the broker's
    # visibility timeout runs out - an hour by default, which for a file Meta
    # stops serving after seven days is most of its life. Rejecting on worker
    # loss puts it back when the process dies.
    task_reject_on_worker_lost=True,
    # One prefetch, so a worker takes the next job only when it has finished
    # this one: a batch of slow sends cannot pile up behind a single slot.
    worker_prefetch_multiplier=1,
    worker_concurrency=4,
    # A publish from a request must not spend nineteen seconds finding out that
    # the broker is down. That was a hundred connection retries at 0.2 s each,
    # paid on every write by a deployment whose worker had stopped: the caller
    # delivers the event in this process instead (app/core/event_bus.py), and a
    # fallback that takes nineteen seconds to decide it is needed is not one.
    # One attempt, a short connect timeout, then the caller's own path.
    task_publish_retry=False,
    task_publish_retry_policy={"max_retries": 0},
    broker_connection_max_retries=0,
    broker_transport_options={
        "max_retries": 0,
        "socket_connect_timeout": 1,
        "socket_timeout": 1,
        "retry_on_timeout": False,
    },
)

# 3. Auto-discover tasks
celery_app.conf.imports = [
    "app.tasks.whatsapp_tasks",
    "app.tasks.email_tasks",
    "app.tasks.ai_tasks",
    "app.tasks.scheduler",
    "app.tasks.retry_tasks",
    "app.tasks.event_tasks",
    "app.tasks.activity_tasks",
    "app.tasks.retention_tasks",
    "app.tasks.export_tasks",
    "app.tasks.dunning_tasks",
    "app.tasks.recurring_tasks",
    # The worker must know the handlers before it can deliver an event. This
    # module registers them on import, so the worker cannot start without them.
    "app.subscribers.registry",
]

# 4. Beat Schedule (Periodic Tasks)
celery_app.conf.beat_schedule = {
    # Scheduler: Checks for future-dated bulk jobs every minute
    "check-scheduled-jobs-every-minute": {
        "task": "check_scheduled_jobs",
        "schedule": 60.0,
    },
    # Retry Worker: Scans for failed messages every 5 minutes
    "retry-failed-messages-every-5-min": {
        "task": "retry_failed_bulk_messages",
        "schedule": 300.0, 
    },
    # Retrieval: embed captured sources that have no vector yet.
    "embed-missing-sources-every-10-min": {
        "task": "embed_missing_sources",
        "schedule": 600.0,
    },
    # Calendar capture: one poll per workspace feed every 15 minutes.
    "poll-calendar-feeds-every-15-min": {
        "task": "poll_calendar_feeds",
        "schedule": 900.0,
    },
    # Tasks: one notification per task whose date has arrived, once a day. The
    # dedupe key on the notification makes a second run in the same day a no-op.
    "notify-due-tasks-daily": {
        "task": "notify_due_tasks",
        "schedule": 86400.0,
    },
    # Money: one reminder per unpaid invoice, once a day. A workspace that has
    # not switched dunning on is skipped entirely, so this task is inert until
    # somebody turns it on.
    "send-invoice-reminders-daily": {
        "task": "send_invoice_reminders",
        "schedule": 86400.0,
    },
    # Recurring invoices: the same shape, and the same safety - a workspace with
    # no active schedule is never looked at, so a deploy cannot invent an invoice.
    "issue-recurring-invoices-daily": {
        "task": "issue_recurring_invoices",
        "schedule": 86400.0,
    },
    # Retention: delete messages older than each workspace's window, once a day.
    # A workspace with no window keeps everything; the task skips those.
    "prune-messages-daily": {
        "task": "prune_messages_past_retention",
        "schedule": 86400.0,
    },
    # Half-written uploads: a document is moved into place only after its row is
    # committed, so a kill mid-write leaves a .part file no row names. Nothing
    # that deletes by row can reach it, so the sweeper ages it out.
    "sweep-half-written-files-daily": {
        "task": "sweep_half_written_files",
        "schedule": 86400.0,
    },
    # Finished exports: delete the file a day after it was built. The row stays.
    "sweep-expired-exports-daily": {
        "task": "sweep_expired_exports",
        "schedule": 86400.0,
    },
    # Assistant context: clear the personal half of calls past their window.
    # The audit half of the row stays.
    "expire-ai-context-daily": {
        "task": "expire_ai_context",
        "schedule": 86400.0,
    },
}