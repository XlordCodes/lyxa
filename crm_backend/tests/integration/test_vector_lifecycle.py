# tests/integration/test_vector_lifecycle.py
"""
What happens to a vector when the row it describes goes away.

The embeddings table holds a plain (source_type, source_id) pair rather than a
foreign key, so the database cannot cascade for us: every delete path has to say
what it does with the vector. These tests pin the answer for the two rows a
person can delete from the product, a lead and a customer's messages, so the
answer is a decision rather than whatever the code happened to do.

Leads are not embedded at all - the assistant's searchable sources are messages
and captured activity - so a deleted lead has no vector to leave behind. The
activities captured against a lead survive the lead (the FK is ON DELETE SET
NULL: the conversation happened), and their vectors keep resolving to a row that
still exists.
"""

import uuid
from datetime import datetime, timezone

import pytest

from app.models.activity import Activity
from app.models.crm import Lead
from app.models.embedding import SOURCE_ACTIVITY, SOURCE_TYPES, Embedding
from app.models.tenant import Tenant


def _vector(value: float):
    return [value] * 1536


def _lead(db_session, tenant_id: int, owner_id: int, name: str = "Vector Lead") -> Lead:
    lead = Lead(tenant_id=tenant_id, name=name, owner_id=owner_id)
    db_session.add(lead)
    db_session.commit()
    db_session.refresh(lead)
    return lead


def _activity_with_vector(db_session, tenant_id: int, lead_id: int, body: str):
    activity = Activity(
        tenant_id=tenant_id,
        channel="email",
        direction="inbound",
        occurred_at=datetime.now(timezone.utc),
        body=body,
        lead_id=lead_id,
    )
    db_session.add(activity)
    db_session.commit()
    db_session.refresh(activity)

    db_session.add(
        Embedding(
            tenant_id=tenant_id,
            source_type=SOURCE_ACTIVITY,
            source_id=activity.id,
            embedding=_vector(0.5),
        )
    )
    db_session.commit()
    return activity


def test_a_lead_is_never_embedded():
    """
    If a lead ever becomes a searchable source, this fails and the delete path
    has to learn about it in the same change.
    """
    assert "lead" not in SOURCE_TYPES
    assert set(SOURCE_TYPES) == {"chat_message", "activity"}


def test_deleting_a_lead_leaves_no_vector_behind(db_session, make_workspace_user):
    from app.services.lead_service import LeadService

    owner = make_workspace_user()
    lead = _lead(db_session, owner.tenant_id, owner.id, name=f"Lead {uuid.uuid4().hex[:6]}")
    lead_id = lead.id
    activity = _activity_with_vector(db_session, owner.tenant_id, lead_id, "Called about the order.")

    LeadService(db_session).bulk_delete_leads(owner.tenant_id, [lead_id])
    db_session.expire_all()

    assert db_session.query(Lead).filter(Lead.id == lead_id).count() == 0
    # Nothing pointed a vector at the lead, because a lead is not a source.
    assert (
        db_session.query(Embedding)
        .filter(Embedding.tenant_id == owner.tenant_id, Embedding.source_id == lead_id)
        .count()
        == 0
    )

    # The activity survives, unattached, and its vector still resolves.
    kept = db_session.query(Activity).filter(Activity.id == activity.id).first()
    assert kept is not None
    assert kept.lead_id is None
    assert (
        db_session.query(Embedding)
        .filter(
            Embedding.tenant_id == owner.tenant_id,
            Embedding.source_type == SOURCE_ACTIVITY,
            Embedding.source_id == activity.id,
        )
        .count()
        == 1
    )


def test_deleting_a_message_takes_its_vector_with_it(db_session, make_workspace_user):
    """
    The message path is the one that was covered before; it stays covered here
    next to the lead path so the two answers are readable side by side.
    """
    from app.services.chat_service import ChatService

    owner = make_workspace_user()
    message = ChatService(db_session).save_incoming(
        owner.tenant_id, "+919999999001", "Do you deliver on Sundays?"
    )
    message_id = message.id
    db_session.add(
        Embedding(
            tenant_id=owner.tenant_id,
            source_type="chat_message",
            source_id=message_id,
            embedding=_vector(0.25),
        )
    )
    db_session.commit()

    from app.services.erasure_service import ErasureService
    from app.models.crm import Contact

    contact = Contact(
        tenant_id=owner.tenant_id,
        name="Sunday Caller",
        phone="+919999999001",
        owner_id=owner.id,
    )
    db_session.add(contact)
    db_session.commit()
    db_session.refresh(contact)

    result = ErasureService(db_session).erase_customer(owner.tenant_id, contact.id)
    db_session.expire_all()

    assert result.messages == 1
    assert result.embeddings == 1
    assert (
        db_session.query(Embedding)
        .filter(Embedding.tenant_id == owner.tenant_id, Embedding.source_id == message_id)
        .count()
        == 0
    )
