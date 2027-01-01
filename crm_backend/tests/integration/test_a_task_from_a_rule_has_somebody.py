# tests/integration/test_a_task_from_a_rule_has_somebody.py
"""
The task a rule creates belongs to a person.

The bug this replaces: `automations._create_task` built its Task without an
owner, while every other way of writing a task down gives it one. The Task model
says why that matters in its own comment - "a task nobody owns is a task nobody
does, and the sweep would have nobody to notify" - and a rule is exactly the path
that writes a task with nobody watching.

The chain is the one the dunning task already uses: the person who owns the
record the rule fired on, then whoever wrote the rule, then the workspace's first
person. A rule that fires on a lead nobody owns still has to produce work
somebody will see.
"""

from datetime import datetime, timedelta, timezone

import pytest

from app.models.automation import Automation
from app.models.crm import Lead
from app.models.task import Task
from app.services.automations import AutomationService

pytestmark = pytest.mark.asyncio


def _rule(db, tenant_id, author_id, **over):
    row = Automation(
        tenant_id=tenant_id,
        name=over.pop("name", "Call them"),
        trigger=over.pop("trigger", "lead.created"),
        wait_minutes=0,
        action="create_task",
        task_title="Call the new lead",
        enabled=True,
        created_by=author_id,
        **over,
    )
    db.add(row)
    db.commit()
    db.refresh(row)
    return row


def _fire(db, tenant_id, subject_type, subject_id):
    service = AutomationService(db)
    service.enqueue(tenant_id, "lead.created", subject_type, subject_id)
    return service.run_due(now=datetime.now(timezone.utc) + timedelta(minutes=1))


async def test_the_task_goes_to_the_person_who_owns_the_lead(
    db_session, make_workspace_user
):
    owner = make_workspace_user()
    author = make_workspace_user(tenant_id=owner.tenant_id)

    lead = Lead(tenant_id=owner.tenant_id, name="Meera", status="new", owner_id=owner.id)
    db_session.add(lead)
    db_session.commit()
    db_session.refresh(lead)

    _rule(db_session, owner.tenant_id, author.id)
    counts = _fire(db_session, owner.tenant_id, "lead", lead.id)
    assert counts["done"] == 1, counts

    task = db_session.query(Task).filter(Task.tenant_id == owner.tenant_id).one()
    assert task.owner_id == owner.id


async def test_the_task_goes_to_whoever_wrote_the_rule_when_the_lead_has_no_owner(
    db_session, make_workspace_user
):
    author = make_workspace_user()

    lead = Lead(tenant_id=author.tenant_id, name="Nobody's", status="new", owner_id=None)
    db_session.add(lead)
    db_session.commit()
    db_session.refresh(lead)

    _rule(db_session, author.tenant_id, author.id)
    counts = _fire(db_session, author.tenant_id, "lead", lead.id)
    assert counts["done"] == 1, counts

    task = db_session.query(Task).filter(Task.tenant_id == author.tenant_id).one()
    assert task.owner_id == author.id
