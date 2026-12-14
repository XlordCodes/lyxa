# tests/integration/test_message_search.py
"""
Search across what customers said.

The box has to find a half-typed word, stay inside the caller's workspace, let a
viewer search without widening what they can see, and answer an empty result
plainly instead of failing.
"""
import uuid
from datetime import datetime, timedelta, timezone

import pytest

from app.core.roles import ROLE_ADMIN, ROLE_MEMBER, ROLE_VIEWER
from app.models.chat import ChatMessage, Conversation
from app.services import message_search

pytestmark = pytest.mark.asyncio


@pytest.fixture
def workspace(test_workspace):
    tenant, _roles = test_workspace
    return tenant


@pytest.fixture
def owner(make_workspace_user, workspace):
    return make_workspace_user(role=ROLE_ADMIN, tenant_id=workspace.id, name="Owner")


def _thread(db_session, tenant_id, number, messages):
    convo = Conversation(
        tenant_id=tenant_id,
        customer_number=number,
        last_message_at=datetime.now(timezone.utc),
    )
    db_session.add(convo)
    db_session.commit()
    db_session.refresh(convo)
    for index, body in enumerate(messages):
        db_session.add(
            ChatMessage(
                tenant_id=tenant_id,
                conversation_id=convo.id,
                message_id=f"wamid.test.{convo.id}.{index}",
                from_number=number,
                text=body,
                message_type="text",
                created_at=datetime.now(timezone.utc) - timedelta(minutes=index),
            )
        )
    db_session.commit()
    return convo


async def test_a_half_typed_word_finds_the_message(
    client, headers_for, db_session, workspace, owner
):
    """Typing "deliv" has to find "delivery", or the box is useless while typing."""
    convo = _thread(db_session, workspace.id, "+919000000501", ["When is the delivery date?"])

    response = await client.get(
        "/v1/api/inbox/search", params={"q": "deliv"}, headers=headers_for(owner)
    )

    assert response.status_code == 200, response.text
    hits = response.json()
    assert len(hits) == 1, hits
    assert hits[0]["conversation_id"] == convo.id
    assert hits[0]["customer_number"] == "+919000000501"
    assert "delivery" in hits[0]["snippet"]


async def test_two_words_must_both_appear(
    client, headers_for, db_session, workspace, owner
):
    _thread(db_session, workspace.id, "+919000000502", ["delivery is late"])
    _thread(db_session, workspace.id, "+919000000503", ["delivery date is Tuesday"])

    response = await client.get(
        "/v1/api/inbox/search", params={"q": "delivery tues"}, headers=headers_for(owner)
    )

    assert response.status_code == 200, response.text
    hits = response.json()
    assert len(hits) == 1, hits
    assert hits[0]["customer_number"] == "+919000000503"


async def test_no_match_is_an_empty_list_not_a_failure(
    client, headers_for, db_session, workspace, owner
):
    """The empty state the screen needs: nothing found is a real answer."""
    _thread(db_session, workspace.id, "+919000000504", ["the parcel arrived"])

    response = await client.get(
        "/v1/api/inbox/search", params={"q": "warranty"}, headers=headers_for(owner)
    )

    assert response.status_code == 200, response.text
    assert response.json() == []


async def test_a_query_too_short_to_mean_anything_returns_nothing(
    client, headers_for, db_session, workspace, owner
):
    _thread(db_session, workspace.id, "+919000000505", ["the parcel arrived"])

    for query in ["", " ", "a"]:
        response = await client.get(
            "/v1/api/inbox/search", params={"q": query}, headers=headers_for(owner)
        )
        assert response.status_code == 200, response.text
        assert response.json() == []


async def test_another_workspace_is_never_searched(
    client, headers_for, db_session, workspace, owner, make_workspace_user
):
    other_owner = make_workspace_user(role=ROLE_ADMIN, name="Other")
    _thread(db_session, other_owner.tenant_id, "+919000000506", ["refund for order 42"])

    response = await client.get(
        "/v1/api/inbox/search", params={"q": "refund"}, headers=headers_for(owner)
    )

    assert response.status_code == 200, response.text
    assert response.json() == []


async def test_a_viewer_may_search_what_they_could_already_open(
    client, headers_for, db_session, workspace, make_workspace_user
):
    viewer = make_workspace_user(role=ROLE_VIEWER, tenant_id=workspace.id, name="Viewer")
    _thread(db_session, workspace.id, "+919000000507", ["size chart please"])

    response = await client.get(
        "/v1/api/inbox/search", params={"q": "size"}, headers=headers_for(viewer)
    )

    assert response.status_code == 200, response.text
    assert len(response.json()) == 1


async def test_punctuation_in_the_query_cannot_break_it(
    client, headers_for, db_session, workspace, owner
):
    """A message with quotes and operators is data, not tsquery syntax."""
    _thread(db_session, workspace.id, "+919000000508", ['"invoice" & copy! (please)'])

    for query in ['"invoice"', "invoice &", "!copy", "()", "a&|!b"]:
        response = await client.get(
            "/v1/api/inbox/search", params={"q": query}, headers=headers_for(owner)
        )
        assert response.status_code == 200, (query, response.text)


async def test_the_snippet_is_plain_text_around_the_match():
    """Cut around the match, and never markup: the screen renders it as a string."""
    body = "<b>delivery</b> on the 14th, " + "x" * 300
    cut = message_search.snippet(body, "deliv")
    assert cut.startswith("<b>delivery</b>")
    assert len(cut) < len(body)
    assert cut.endswith("…")


async def test_the_query_keeps_every_word_and_prefixes_the_last():
    assert message_search.to_tsquery("delivery dat") == "delivery & dat:*"
    assert message_search.to_tsquery("  ") is None
    assert message_search.to_tsquery("a&|!b") == "a & b:*"


# ---------------------------------------------------------------------------
# The same question, asked by the role the API connects as.
#
# The rest of this file runs on the owner connection, which is a superuser on
# the CI service, so row level security is bypassed for it: a passing isolation
# test there would pass whether the policy existed or not. This one opens a
# connection as the application role, seeds a workspace the caller does not
# belong to, and asks the search for it anyway.
# ---------------------------------------------------------------------------
import os  # noqa: E402

from sqlalchemy import create_engine, text as sql_text  # noqa: E402
from sqlalchemy.orm import Session as RawSession  # noqa: E402

APP_ROLE_URL = os.environ.get("RLS_APP_DATABASE_URL")


async def test_the_search_cannot_reach_another_workspace_as_the_app_role():
    if not APP_ROLE_URL:
        pytest.fail(
            "RLS_APP_DATABASE_URL is not set, so the application-role check did not run. "
            "This fails rather than skips: a skip reports success for a check that never ran."
        )

    from app.database import engine as owner_engine

    marker = f"leakprobe{uuid.uuid4().hex[:8]}"
    with owner_engine.begin() as seed:
        caller = seed.execute(
            sql_text("INSERT INTO tenants (name) VALUES (:n) RETURNING id"),
            {"n": f"caller {marker}"},
        ).scalar_one()
        other = seed.execute(
            sql_text("INSERT INTO tenants (name) VALUES (:n) RETURNING id"),
            {"n": f"other {marker}"},
        ).scalar_one()
        caller_convo = seed.execute(
            sql_text(
                "INSERT INTO conversations (tenant_id, customer_number) "
                "VALUES (:t, :n) RETURNING id"
            ),
            {"t": caller, "n": "+919000000601"},
        ).scalar_one()
        other_convo = seed.execute(
            sql_text(
                "INSERT INTO conversations (tenant_id, customer_number) "
                "VALUES (:t, :n) RETURNING id"
            ),
            {"t": other, "n": "+919000000602"},
        ).scalar_one()
        for tenant, convo, number in (
            (caller, caller_convo, "+919000000601"),
            (other, other_convo, "+919000000602"),
        ):
            seed.execute(
                sql_text(
                    "INSERT INTO chat_messages "
                    "(tenant_id, conversation_id, message_id, from_number, text, message_type, created_at) "
                    "VALUES (:t, :c, :m, :n, :body, 'text', now())"
                ),
                {
                    "t": tenant,
                    "c": convo,
                    "m": f"wamid.{marker}.{tenant}",
                    "n": number,
                    "body": f"{marker} refund for order 98765",
                },
            )

    try:
        role_engine = create_engine(APP_ROLE_URL, pool_size=1, max_overflow=0)
        try:
            with RawSession(role_engine) as session:
                session.execute(
                    sql_text("SELECT set_config('app.current_tenant', :v, true)"),
                    {"v": str(caller)},
                )

                # Asked for the caller's workspace: only the caller's message.
                own = message_search.search(session, tenant_id=caller, query=marker, limit=10)
                assert [hit.customer_number for hit in own] == ["+919000000601"], own

                # Asked for the other workspace on purpose. The application filter
                # would already hide it; the policy has to hide it too, so a bug
                # in that filter cannot become a leak.
                session.execute(
                    sql_text("SELECT set_config('app.current_tenant', :v, true)"),
                    {"v": str(caller)},
                )
                leaked = message_search.search(session, tenant_id=other, query=marker, limit=10)
                assert leaked == [], leaked

                # And the row is really there, so the empty answer above is the
                # policy working rather than a probe that seeded nothing.
                both = session.execute(
                    sql_text(
                        "SELECT count(*) FROM chat_messages WHERE message_id LIKE :p"
                    ),
                    {"p": f"wamid.{marker}.%"},
                ).scalar_one()
                assert both == 1, both
        finally:
            role_engine.dispose()
        with owner_engine.connect() as check:
            seen_by_owner = check.execute(
                sql_text("SELECT count(*) FROM chat_messages WHERE message_id LIKE :p"),
                {"p": f"wamid.{marker}.%"},
            ).scalar_one()
        assert seen_by_owner == 2, seen_by_owner
    finally:
        with owner_engine.begin() as cleanup:
            cleanup.execute(
                sql_text("DELETE FROM chat_messages WHERE message_id LIKE :p"),
                {"p": f"wamid.{marker}.%"},
            )
            cleanup.execute(
                sql_text("DELETE FROM conversations WHERE id IN (:a, :b)"),
                {"a": caller_convo, "b": other_convo},
            )
            cleanup.execute(
                sql_text("DELETE FROM tenants WHERE id IN (:a, :b)"),
                {"a": caller, "b": other},
            )
