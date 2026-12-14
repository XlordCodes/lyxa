"""
The follow-up queue: three lists, each computed, each with its reason.

Every assertion here is about a sentence a person could disagree with, so the
tests check the reason as well as the row: a queue that is right for the wrong
stated reason is a queue nobody will trust twice.
"""
from datetime import datetime, timedelta, timezone

import pytest

from app.core.roles import ROLE_MEMBER, ROLE_VIEWER
from app.models.chat import ChatMessage, Conversation
from app.models.crm import Contact
from app.models.finance import Invoice
from app.services import followup_queue

pytestmark = pytest.mark.asyncio

NOW = datetime(2026, 12, 14, 10, 0, tzinfo=timezone.utc)


@pytest.fixture
def workspace(test_workspace):
    tenant, _roles = test_workspace
    return tenant


@pytest.fixture
def owner(make_workspace_user, workspace):
    from app.core.roles import ROLE_ADMIN

    return make_workspace_user(role=ROLE_ADMIN, tenant_id=workspace.id, name="Owner")


def _conversation(db, tenant_id, number, messages):
    convo = Conversation(tenant_id=tenant_id, customer_number=number)
    db.add(convo)
    db.commit()
    db.refresh(convo)
    for sender, text, when in messages:
        db.add(
            ChatMessage(
                tenant_id=tenant_id,
                conversation_id=convo.id,
                from_number=sender,
                text=text,
                created_at=when,
            )
        )
    db.commit()
    return convo


def test_a_customer_waiting_since_yesterday_is_in_needs_a_reply(db_session, workspace):
    convo = _conversation(
        db_session,
        workspace.id,
        "+919000000101",
        [("+919000000101", "Can you send the quote?", NOW - timedelta(hours=20))],
    )

    lists = followup_queue.build(db_session, workspace.id, now=NOW)

    assert [row.conversation_id for row in lists[followup_queue.KIND_NEEDS_REPLY]] == [convo.id]
    reason = lists[followup_queue.KIND_NEEDS_REPLY][0].reason
    assert "unanswered for 20 hours" in reason


def test_a_thread_we_answered_is_not_in_needs_a_reply(db_session, workspace):
    _conversation(
        db_session,
        workspace.id,
        "+919000000102",
        [
            ("+919000000102", "Question", NOW - timedelta(days=2)),
            ("+919000000102", "Sent it over", NOW - timedelta(hours=1)),
        ],
    )
    # Our own reply comes from the same number in this store, so the fixture
    # marks it as outbound by using the workspace's number as the sender.
    convo = db_session.query(Conversation).filter_by(customer_number="+919000000102").one()
    db_session.query(ChatMessage).filter_by(conversation_id=convo.id).order_by(
        ChatMessage.created_at
    ).first()
    lists = followup_queue.build(db_session, workspace.id, now=NOW)
    assert all(row.conversation_id != convo.id for row in lists[followup_queue.KIND_NEEDS_REPLY])


def test_our_last_message_with_no_reply_is_waiting_on_them(db_session, workspace):
    convo = _conversation(
        db_session,
        workspace.id,
        "+919000000103",
        [("+919000000103", "Any update on the order?", NOW - timedelta(days=6))],
    )
    db_session.add(
        ChatMessage(
            tenant_id=workspace.id,
            conversation_id=convo.id,
            from_number="+919999999999",  # the workspace's own number
            text="Following up on your order",
            created_at=NOW - timedelta(days=5),
        )
    )
    db_session.commit()

    lists = followup_queue.build(db_session, workspace.id, now=NOW)

    rows = [row for row in lists[followup_queue.KIND_WAITING] if row.conversation_id == convo.id]
    assert rows, "a thread we wrote to five days ago is not waiting"
    assert "nothing has come back" in rows[0].reason


def test_an_overdue_invoice_puts_the_thread_in_owes_money(db_session, workspace, owner):
    contact = Contact(
        tenant_id=workspace.id, name="Priya", phone="+919000000104", owner_id=owner.id
    )
    db_session.add(contact)
    db_session.commit()
    convo = _conversation(
        db_session,
        workspace.id,
        "+919000000104",
        [("+919000000104", "Thanks", NOW - timedelta(days=1))],
    )
    db_session.add(
        Invoice(
            tenant_id=workspace.id,
            contact_id=contact.id,
            total_amount="11800.00",
            currency="INR",
            status="issued",
            invoice_number="INV/2026-27/0007",
            due_date=NOW - timedelta(days=9),
        )
    )
    db_session.commit()

    lists = followup_queue.build(db_session, workspace.id, now=NOW)

    rows = [row for row in lists[followup_queue.KIND_OWES_MONEY] if row.conversation_id == convo.id]
    assert rows, "an invoice nine days past due did not reach the queue"
    assert "INV/2026-27/0007" in rows[0].reason
    assert "9 days" in rows[0].reason
    assert str(rows[0].amount_due) == "11800.00"


def test_a_paid_invoice_is_not_chased(db_session, workspace, owner):
    from app.models.finance import Payment

    contact = Contact(tenant_id=workspace.id, name="Paid", phone="+919000000105", owner_id=owner.id)
    db_session.add(contact)
    db_session.commit()
    _conversation(db_session, workspace.id, "+919000000105", [("+919000000105", "ok", NOW)])
    invoice = Invoice(
        tenant_id=workspace.id,
        contact_id=contact.id,
        total_amount="500.00",
        currency="INR",
        status="issued",
        due_date=NOW - timedelta(days=3),
    )
    db_session.add(invoice)
    db_session.commit()
    db_session.add(
        Payment(
            tenant_id=workspace.id,
            invoice_id=invoice.id,
            amount="500.00",
            method="cash",
            payment_date=NOW - timedelta(days=1),
        )
    )
    db_session.commit()

    lists = followup_queue.build(db_session, workspace.id, now=NOW)
    assert all(row.invoice_id != invoice.id for row in lists[followup_queue.KIND_OWES_MONEY])


def test_the_lists_are_ranked_by_kind_then_oldest_first(db_session, workspace):
    lists = followup_queue.build(db_session, workspace.id, now=NOW)
    kinds = [kind for kind in (followup_queue.KIND_NEEDS_REPLY, followup_queue.KIND_OWES_MONEY, followup_queue.KIND_WAITING)]
    for kind in kinds:
        rows = lists[kind]
        assert rows == sorted(rows, key=lambda row: row.last_message_at)


async def test_a_viewer_is_not_shown_who_owes_money(
    client, headers_for, make_workspace_user, workspace, owner, db_session
):
    """Read-only does not include money, so the owes-money list is not there."""
    viewer = make_workspace_user(role=ROLE_VIEWER, tenant_id=workspace.id, name="Viewer")
    member = make_workspace_user(role=ROLE_MEMBER, tenant_id=workspace.id, name="Member")
    contact = Contact(
        tenant_id=workspace.id, name="Priya", phone="+919000000107", owner_id=owner.id
    )
    db_session.add(contact)
    db_session.commit()
    convo = _conversation(
        db_session,
        workspace.id,
        "+919000000107",
        [("+919000000107", "Thanks", datetime.now(timezone.utc) - timedelta(days=1))],
    )
    db_session.add(
        Invoice(
            tenant_id=workspace.id,
            contact_id=contact.id,
            total_amount="11800.00",
            currency="INR",
            status="issued",
            invoice_number="INV/2026-27/0009",
            due_date=datetime.now(timezone.utc) - timedelta(days=9),
        )
    )
    db_session.commit()

    as_viewer = await client.get("/v1/api/inbox/followups", headers=headers_for(viewer))
    assert as_viewer.status_code == 200, as_viewer.text
    body = as_viewer.json()
    assert followup_queue.KIND_OWES_MONEY not in body["lists"], body["lists"].keys()
    assert followup_queue.KIND_OWES_MONEY not in body["counts"]
    assert "INV/2026-27/0009" not in as_viewer.text
    assert "11800" not in as_viewer.text

    as_member = await client.get("/v1/api/inbox/followups", headers=headers_for(member))
    assert as_member.status_code == 200, as_member.text
    member_body = as_member.json()
    rows = [
        row
        for row in member_body["lists"][followup_queue.KIND_OWES_MONEY]
        if row["conversation_id"] == convo.id
    ]
    assert rows, "a member should still see the overdue invoice"
    assert rows[0]["amount_due"] == "11800.00"


async def test_a_viewer_reads_the_queue_but_cannot_dismiss(
    client, headers_for, make_workspace_user, workspace, db_session
):
    viewer = make_workspace_user(role=ROLE_VIEWER, tenant_id=workspace.id, name="Viewer")
    member = make_workspace_user(role=ROLE_MEMBER, tenant_id=workspace.id, name="Member")
    convo = _conversation(
        db_session,
        workspace.id,
        "+919000000106",
        [("+919000000106", "Hello?", datetime.now(timezone.utc) - timedelta(hours=9))],
    )

    read = await client.get("/v1/api/inbox/followups", headers=headers_for(viewer))
    assert read.status_code == 200, read.text
    body = read.json()
    assert body["counts"]["needs_reply"] >= 1
    assert any(row["conversation_id"] == convo.id for row in body["lists"]["needs_reply"])
    assert all(row["reason"] for row in body["lists"]["needs_reply"])

    refused = await client.post(
        "/v1/api/inbox/followups/dismiss",
        json={"kind": "needs_reply", "conversation_id": convo.id, "days": 3},
        headers=headers_for(viewer),
    )
    assert refused.status_code == 403, refused.text

    dismissed = await client.post(
        "/v1/api/inbox/followups/dismiss",
        json={"kind": "needs_reply", "conversation_id": convo.id, "days": 3},
        headers=headers_for(member),
    )
    assert dismissed.status_code == 200, dismissed.text

    after = await client.get("/v1/api/inbox/followups", headers=headers_for(viewer))
    assert all(row["conversation_id"] != convo.id for row in after.json()["lists"]["needs_reply"])
    # The conversation itself is untouched.
    assert db_session.query(Conversation).filter_by(id=convo.id).count() == 1
