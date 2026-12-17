# tests/integration/test_offboarding_keeps_history.py
"""
Removing a member: it has to work, and it must not delete the business.

It did neither. Six foreign keys to users were NO ACTION, so a delete answered
500 for anyone who had ever acted - which is every real member - and the first
one it hit was the audit trail. Three more were ON DELETE CASCADE on records
that belong to the business rather than to the person: a member's contacts,
tasks and leads would have gone with them.

What this pins:

- the delete succeeds for a member with audit rows, a contact, a task, a lead, a
  deal, an AI call, an ingest key and a live session;
- the business records survive, unowned, and the audit rows keep their history
  with the actor nulled and the email kept;
- the person's own rows - the session here - go with the account.
"""

import uuid
from datetime import datetime, timedelta, timezone

import pytest
from httpx import AsyncClient
from sqlalchemy.orm import Session

from app.authentication.hashing import hash_password
from app.authentication.router import create_access_token
from app.models.ai_call import AiCall
from app.models.audit import ActivityFeed, AuditLog
from app.models.auth import Role, User
from app.models.crm import Contact, Deal, Lead
from app.models.ingest_key import IngestKey
from app.models.task import Task
from app.models.tenant import Tenant

pytestmark = pytest.mark.asyncio


def _headers_for(user: User) -> dict:
    token = create_access_token(
        data={"sub": user.email, "id": user.id, "tenant_id": user.tenant_id},
        expires_delta=timedelta(minutes=30),
    )
    return {"Authorization": f"Bearer {token}", "X-Confirm-Password": "SecurePass123!"}


def _workspace_with_two_members(db: Session):
    tenant = Tenant(name=f"Offboard {uuid.uuid4().hex[:6]}")
    db.add(tenant)
    db.commit()
    db.refresh(tenant)

    admin_role = Role(tenant_id=tenant.id, name="admin")
    member_role = Role(tenant_id=tenant.id, name="member")
    db.add_all([admin_role, member_role])
    db.commit()
    db.refresh(admin_role)
    db.refresh(member_role)

    def person(role: Role, name: str) -> User:
        user = User(
            email=f"{name.lower()}_{uuid.uuid4().hex[:8]}@example.com",
            hashed_password=hash_password("SecurePass123!"),
            name=name,
            tenant_id=tenant.id,
            role_id=role.id,
        )
        db.add(user)
        db.commit()
        db.refresh(user)
        return user

    return tenant, person(admin_role, "Admin"), person(member_role, "Leaver")


def _everything_the_member_touched(db: Session, tenant_id: int, member: User):
    """One of each thing that used to block the delete, or die with it."""
    contact = Contact(
        tenant_id=tenant_id, name="Customer Of The Leaver", owner_id=member.id,
        phone=f"+1555{uuid.uuid4().int % 10**7:07d}",
    )
    db.add(contact)
    db.commit()
    db.refresh(contact)

    task = Task(
        tenant_id=tenant_id, title="Call the customer back", owner_id=member.id,
        created_by=member.id,
    )
    lead = Lead(tenant_id=tenant_id, name="Leaver's Lead", owner_id=member.id)
    db.add(lead)
    db.commit()
    db.refresh(lead)
    deal = Deal(
        tenant_id=tenant_id, lead_id=lead.id, value_cents=5000, seller_id=member.id
    )
    audit = AuditLog(
        tenant_id=tenant_id, actor_id=member.id, entity="contact", entity_id=contact.id,
        action="created",
    )
    feed = ActivityFeed(tenant_id=tenant_id, user_id=member.id, message="added a contact")
    call = AiCall(
        tenant_id=tenant_id, user_id=member.id, function_name="search", outcome="answered"
    )
    key = IngestKey(
        tenant_id=tenant_id, label="leaver key", prefix="leaver", key_hash="0" * 64,
        created_by=member.id,
    )
    db.add_all([task, lead, deal, audit, feed, call, key])
    db.commit()

    return {
        "contact": contact.id,
        "task": task.id,
        "lead": lead.id,
        "deal": deal.id,
        "audit": audit.id,
        "feed": feed.id,
        "call": call.id,
        "key": key.id,
    }


async def test_a_member_who_has_done_things_can_be_removed_without_losing_history(
    client: AsyncClient, db_session: Session
):
    tenant, admin, member = _workspace_with_two_members(db_session)
    rows = _everything_the_member_touched(db_session, tenant.id, member)
    member_email = member.email

    # A live session: the person is signed in somewhere right now.
    live = await client.post(
        "/v1/api/auth/token",
        data={"username": member_email, "password": "SecurePass123!"},
    )
    assert live.status_code in (200, 201), live.text
    assert (
        db_session.execute(
            __import__("sqlalchemy").text(
                "SELECT count(*) FROM user_sessions WHERE user_id = :uid"
            ),
            {"uid": member.id},
        ).scalar()
        > 0
    ), "the fixture did not create a session"

    response = await client.delete(
        f"/v1/api/auth/users/{member.id}", headers=_headers_for(admin)
    )
    assert response.status_code == 204, response.text

    db_session.expire_all()

    # The person is gone, with their own rows.
    assert db_session.get(User, member.id) is None
    sessions = db_session.execute(
        __import__("sqlalchemy").text(
            "SELECT count(*) FROM user_sessions WHERE user_id = :uid"
        ),
        {"uid": member.id},
    ).scalar()
    assert sessions == 0, "a removed member's session outlived the account"

    # The business's records are not, and they say nobody owns them.
    contact = db_session.get(Contact, rows["contact"])
    task = db_session.get(Task, rows["task"])
    lead = db_session.get(Lead, rows["lead"])
    deal = db_session.get(Deal, rows["deal"])
    assert contact is not None and contact.owner_id is None
    assert task is not None and task.owner_id is None and task.created_by is None
    assert lead is not None and lead.owner_id is None
    assert deal is not None and deal.seller_id is None
    assert db_session.get(AiCall, rows["call"]) is not None
    assert db_session.get(IngestKey, rows["key"]) is not None

    # The trail keeps what happened, and who did it, without the account.
    audit = db_session.get(AuditLog, rows["audit"])
    assert audit is not None
    assert audit.actor_id is None
    assert audit.actor_email == member_email
    assert audit.action == "created"
    feed = db_session.get(ActivityFeed, rows["feed"])
    assert feed is not None and feed.user_id is None


async def test_the_audit_trail_still_names_the_actor_after_the_account_is_gone(
    client: AsyncClient, db_session: Session
):
    """The screen an auditor reads: the email survives, the account does not."""
    tenant, admin, member = _workspace_with_two_members(db_session)
    member_email = member.email
    db_session.add(
        AuditLog(
            tenant_id=tenant.id, actor_id=member.id, entity="invoice", entity_id=1,
            action="issued",
        )
    )
    db_session.commit()

    response = await client.delete(
        f"/v1/api/auth/users/{member.id}", headers=_headers_for(admin)
    )
    assert response.status_code == 204, response.text

    listed = await client.get("/v1/api/audit/logs", headers=_headers_for(admin))
    assert listed.status_code == 200, listed.text
    rows = listed.json()
    rows = rows if isinstance(rows, list) else rows.get("items", [])
    issued = [row for row in rows if row.get("action") == "issued"]
    assert issued, f"the audit row did not survive: {rows}"
    assert issued[0].get("actor_email") == member_email
