# tests/integration/test_chat_pagination.py
"""
A long thread has to be readable to its beginning.

The route used to answer with the newest fifty messages and nothing else, so a
conversation past that simply stopped - the older messages were not behind a
button, they were never sent, and nothing said so.

The cursor is a message id, not a timestamp: two messages can share a second,
and a timestamp cursor then either repeats one or skips one. These tests walk a
sixty-message thread two pages at a time and check the union is exactly the
sixty, in order, with no repeats.
"""

import pytest
from httpx import AsyncClient

from app.models.chat import ChatMessage, Conversation

pytestmark = pytest.mark.asyncio

TOTAL = 60
PAGE = 50


def _thread(db, tenant_id: int, number: str, count: int) -> Conversation:
    convo = Conversation(tenant_id=tenant_id, customer_number=number)
    db.add(convo)
    db.commit()
    db.refresh(convo)
    for index in range(count):
        db.add(
            ChatMessage(
                tenant_id=tenant_id,
                conversation_id=convo.id,
                from_number=number,
                text=f"message {index}",
            )
        )
    db.commit()
    return convo


def _headers(user) -> dict:
    from app.authentication.router import create_access_token

    token = create_access_token(
        data={
            "sub": user.email,
            "id": user.id,
            "tenant_id": user.tenant_id,
            "tv": user.token_version or 0,
        }
    )
    return {"Authorization": f"Bearer {token}"}


async def test_a_long_thread_can_be_read_to_its_beginning(
    client: AsyncClient, db_session, make_workspace_user
):
    user = make_workspace_user(name="Owner")
    convo = _thread(db_session, user.tenant_id, "+919444285541", TOTAL)
    headers = _headers(user)

    first = await client.get(
        f"/v1/api/chat/conversations/{convo.id}", params={"limit": PAGE}, headers=headers
    )
    assert first.status_code == 200, first.text
    page = first.json()
    assert len(page["items"]) == PAGE
    assert page["next_before"] is not None
    # Newest first.
    ids = [item["id"] for item in page["items"]]
    assert ids == sorted(ids, reverse=True)

    second = await client.get(
        f"/v1/api/chat/conversations/{convo.id}",
        params={"limit": PAGE, "before": page["next_before"]},
        headers=headers,
    )
    older = second.json()
    assert len(older["items"]) == TOTAL - PAGE
    assert older["next_before"] is None

    every_id = ids + [item["id"] for item in older["items"]]
    assert len(every_id) == len(set(every_id)) == TOTAL
    assert every_id == sorted(every_id, reverse=True)


async def test_a_thread_that_fits_in_one_page_says_there_is_no_more(
    client: AsyncClient, db_session, make_workspace_user
):
    user = make_workspace_user(name="Owner")
    convo = _thread(db_session, user.tenant_id, "+919444285542", 3)

    answer = await client.get(f"/v1/api/chat/conversations/{convo.id}", headers=_headers(user))
    body = answer.json()
    assert len(body["items"]) == 3
    assert body["next_before"] is None


async def test_a_cursor_from_another_thread_does_not_reach_into_this_one(
    client: AsyncClient, db_session, make_workspace_user
):
    """
    The cursor is an id, and ids are global. A cursor taken from a different
    conversation must page this conversation, not that one: the query filters on
    the conversation as well.
    """
    user = make_workspace_user(name="Owner")
    ours = _thread(db_session, user.tenant_id, "+919444285543", 5)
    theirs = _thread(db_session, user.tenant_id, "+919444285544", 5)
    headers = _headers(user)

    other_page = await client.get(
        f"/v1/api/chat/conversations/{theirs.id}", headers=headers
    )
    foreign_cursor = other_page.json()["items"][0]["id"]

    answer = await client.get(
        f"/v1/api/chat/conversations/{ours.id}",
        params={"before": foreign_cursor},
        headers=headers,
    )
    items = answer.json()["items"]
    # Everything in our thread is older than the other thread's newest message
    # only if ids say so; what must never happen is a message from the other
    # thread appearing here.
    assert all(item["conversation_id"] == ours.id for item in items)


async def test_another_workspace_still_gets_a_404(
    client: AsyncClient, db_session, make_workspace_user
):
    ours = make_workspace_user(name="Ours")
    theirs = make_workspace_user(name="Theirs")
    convo = _thread(db_session, ours.tenant_id, "+919444285545", 3)

    answer = await client.get(
        f"/v1/api/chat/conversations/{convo.id}", headers=_headers(theirs)
    )
    assert answer.status_code == 404
