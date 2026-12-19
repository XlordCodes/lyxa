# What the provider said about a number, and why the record changed
#
# The class: a fact that changes without saying who changed it. whatsapp_state
# was written by four paths - an inbound message, an accepted send, a refused
# send, and the same again through the template route - and the record kept only
# the current value. A rep who found "Not on WhatsApp" on a customer had no way
# to learn whether Meta had refused a message a week ago or whether somebody had
# typed the number wrong, and the two call for different things.
#
# The audit trail carries it: old value, new value, and the cause as a sentence
# naming the path that proved it. Only a change is an event - every inbound
# message confirms a number already known to be on WhatsApp, and a row for each
# of those would bury the two entries that matter.

import uuid

import pytest
from sqlalchemy.orm import Session

from app.models.audit import AuditLog
from app.models.crm import Contact
from app.models.tenant import Tenant
from app.services import whatsapp_gate

pytestmark = pytest.mark.asyncio


def _contact(db: Session, tenant_id: int, phone: str, state=None) -> Contact:
    contact = Contact(
        tenant_id=tenant_id,
        name=f"Customer {uuid.uuid4().hex[:6]}",
        email=f"w_{uuid.uuid4().hex[:8]}@example.com",
        phone=phone,
        whatsapp_state=state,
    )
    db.add(contact)
    db.commit()
    db.refresh(contact)
    return contact


def _rows(db: Session, contact_id: int) -> list[AuditLog]:
    db.expire_all()
    return (
        db.query(AuditLog)
        .filter(AuditLog.entity == "Contact", AuditLog.entity_id == contact_id)
        .order_by(AuditLog.id.asc())
        .all()
    )


def test_a_refusal_is_recorded_with_old_value_new_value_and_the_cause(
    db_session: Session, make_workspace_user
):
    me = make_workspace_user(role="admin")
    contact = _contact(db_session, me.tenant_id, "+919000000021", state=whatsapp_gate.WHATSAPP_ON)

    whatsapp_gate.record_whatsapp_state(
        db_session,
        me.tenant_id,
        "+919000000021",
        whatsapp_gate.WHATSAPP_NOT_ON,
        cause="WhatsApp refused a message to this number with 131026: no WhatsApp account.",
    )

    rows = _rows(db_session, contact.id)
    assert len(rows) == 1, rows
    row = rows[0]
    assert row.action == "whatsapp_state_changed"
    assert row.changes["whatsapp_state"] == {"old": "on", "new": "not_on"}
    assert "131026" in row.meta["cause"]
    assert row.tenant_id == me.tenant_id


def test_an_inbound_message_is_the_cause_when_it_flips_the_record_back(
    db_session: Session, make_workspace_user
):
    me = make_workspace_user(role="admin")
    contact = _contact(db_session, me.tenant_id, "+919000000022", state=whatsapp_gate.WHATSAPP_NOT_ON)

    whatsapp_gate.record_whatsapp_state(
        db_session,
        me.tenant_id,
        "+919000000022",
        whatsapp_gate.WHATSAPP_ON,
        cause="An inbound message arrived from this number.",
    )

    rows = _rows(db_session, contact.id)
    assert len(rows) == 1
    assert rows[0].changes["whatsapp_state"] == {"old": "not_on", "new": "on"}
    assert "inbound message" in rows[0].meta["cause"]


def test_a_confirmation_that_changes_nothing_is_not_an_event(
    db_session: Session, make_workspace_user
):
    # The first message from a new number is a change; the second is not. A row
    # per inbound message would make the trail unreadable exactly where it is
    # most useful.
    me = make_workspace_user(role="admin")
    contact = _contact(db_session, me.tenant_id, "+919000000023", state=whatsapp_gate.WHATSAPP_ON)

    for _ in range(3):
        whatsapp_gate.record_whatsapp_state(
            db_session,
            me.tenant_id,
            "+919000000023",
            whatsapp_gate.WHATSAPP_ON,
            cause="An inbound message arrived from this number.",
        )

    assert _rows(db_session, contact.id) == []
    # The check time still moves: "when did we last hear from them" is a
    # different fact from "did the answer change".
    db_session.expire_all()
    assert db_session.get(Contact, contact.id).whatsapp_checked_at is not None


def test_a_number_with_no_contact_records_nothing(
    db_session: Session, make_workspace_user
):
    # There is no record to put the fact on, and inventing one to hold a failure
    # would create a customer out of a typo.
    me = make_workspace_user(role="admin")

    result = whatsapp_gate.record_whatsapp_state(
        db_session,
        me.tenant_id,
        "+919000000099",
        whatsapp_gate.WHATSAPP_NOT_ON,
        cause="WhatsApp refused a message to this number with 131026: no WhatsApp account.",
    )

    assert result is None
    db_session.expire_all()
    # Scoped to this workspace: the gate runs the whole suite against one
    # database, and a global count is a test that depends on what ran before it.
    assert (
        db_session.query(AuditLog)
        .filter(
            AuditLog.action == "whatsapp_state_changed",
            AuditLog.tenant_id == me.tenant_id,
        )
        .count()
        == 0
    )
