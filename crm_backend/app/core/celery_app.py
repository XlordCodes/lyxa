# app/core/celery_app.py
import os
from celery import Celery
from app.core.config import settings

# Construct Redis URL from settings
REDIS_URL = f"redis://{settings.REDIS_HOST}:{settings.REDIS_PORT}/0"

# 1. Initialize Celery
celery_app = Celery(
    "worker",
    broker=REDIS_URL,
    backend=REDIS_URL
)

# 2. Configuration
celery_app.conf.update(
    task_serializer="json",
    accept_content=["json"],
    result_serializer="json",
    timezone="UTC",
    enable_utc=True,
    broker_connection_retry_on_startup=True,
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
    # Retention: delete messages older than each workspace's window, once a day.
    # A workspace with no window keeps everything; the task skips those.
    "prune-messages-daily": {
        "task": "prune_messages_past_retention",
        "schedule": 86400.0,
    },
    # Assistant context: clear the personal half of calls past their window.
    # The audit half of the row stays.
    "expire-ai-context-daily": {
        "task": "expire_ai_context",
        "schedule": 86400.0,
    },
}