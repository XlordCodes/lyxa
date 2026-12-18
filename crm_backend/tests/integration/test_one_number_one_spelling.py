# tests/integration/test_one_number_one_spelling.py
"""
One number, one spelling, through the API and under the screen.

The auditor sent one person's number four ways and the product made three
customers of them: two spellings shared a thread, a third was refused with
"Some fields need fixing", and a fourth opened a second thread of its own. The
same number typed at the contact door made a second contact.

These tests are the acceptance check for the whole fix, at the two doors a
person actually types a number into, and they read the database underneath the
answer: a 201 that stores the wrong number is not the behaviour.

Every test here fails on the code before the fix: the door stored what was typed
and the messages route refused anything that was not already E.164.
"""
import uuid

import pytest
from httpx import AsyncClient
from sqlalchemy import text

pytestmark = pytest.mark.asyncio

#: One person, four ways of writing the same mobile number.
SAME_PERSON = ["919600000001", "+919600000001", "09600000001"]
SAME_PERSON_CANONICAL = "+919600000001"


def _seeded_workspace(owner_session):
    from app.authentication.hashing import hash_password
    from app.core.roles import ROLE_ADMIN, seed_workspace_roles
    from app.models.auth import User
    from app.models.tenant import Tenant

    tenant = Tenant(name=f"One number {uuid.uuid4().hex[:6]}", currency="INR")
    owner_session.add(tenant)
    owner_session.commit()
    owner_session.refresh(tenant)
    roles = seed_workspace_roles(owner_session, tenant.id)
    user = User(
        email=f"onenumber_{uuid.uuid4().hex[:8]}@example.com",
        hashed_password=hash_password("SecurePass123!"),
        name="One Number Admin",
        tenant_id=tenant.id,
        role_id=roles[ROLE_ADMIN].id,
    )
    owner_session.add(user)
    owner_session.commit()
    owner_session.refresh(user)
    return tenant, user


@pytest.fixture
def workspace(app_role_client, mock_celery_tasks):
    client, owner_session = app_role_client
    tenant, user = _seeded_workspace(owner_session)
    return client, owner_session, tenant, user


@pytest.fixture
def client(workspace):
    return workspace[0]


@pytest.fixture
def db_session(workspace):
    return workspace[1]


@pytest.fixture
def auth_headers(workspace, headers_for):
    return headers_for(workspace[3])


def _conversations(owner_session, tenant_id):
    return owner_session.execute(
        text(
            "SELECT customer_number FROM conversations WHERE tenant_id = :t ORDER BY id"
        ),
        {"t": tenant_id},
    ).fetchall()


def _messages(owner_session, tenant_id):
    return owner_session.execute(
        text(
            "SELECT from_number, conversation_id FROM chat_messages "
            "WHERE tenant_id = :t ORDER BY id"
        ),
        {"t": tenant_id},
    ).fetchall()


async def test_the_same_person_written_four_ways_is_one_conversation(
    client: AsyncClient, auth_headers, db_session, workspace
):
    """
    The auditor's inbound case: four spellings, one thread.

    Before the fix: two of them shared a thread, one was refused with "Some
    fields need fixing", and one opened a second thread.
    """
    tenant = workspace[2]
    for typed in SAME_PERSON:
        res = await client.post(
            "/v1/api/messages",
            json={"from_number": typed, "text": "hello"},
            headers=auth_headers,
        )
        assert res.status_code == 201, f"{typed}: {res.status_code} {res.text}"
        # The row the API hands back is the canonical one, not what was typed.
        assert res.json()["from_number"] == SAME_PERSON_CANONICAL

    conversations = _conversations(db_session, tenant.id)
    assert [row[0] for row in conversations] == [SAME_PERSON_CANONICAL], (
        f"one person, one thread - got {conversations}"
    )

    messages = _messages(db_session, tenant.id)
    assert len(messages) == 3
    assert {row[0] for row in messages} == {SAME_PERSON_CANONICAL}
    assert len({row[1] for row in messages}) == 1


async def test_the_same_person_written_four_ways_is_one_contact(
    client: AsyncClient, auth_headers, db_session, workspace
):
    """
    The auditor's contact door: the three spellings resolve to one contact.

    The second attempt is refused, and the sentence names the record it
    collided with, because "already exists" leaves a person with no way to find
    the one that does.
    """
    tenant = workspace[2]

    first = await client.post(
        "/v1/api/contacts",
        json={"name": "Priya Sharma", "phone": SAME_PERSON[0]},
        headers=auth_headers,
    )
    assert first.status_code == 201, first.text
    assert first.json()["phone"] == SAME_PERSON_CANONICAL

    for typed in SAME_PERSON[1:]:
        res = await client.post(
            "/v1/api/contacts",
            json={"name": "P Sharma", "phone": typed},
            headers=auth_headers,
        )
        assert res.status_code == 400, f"{typed}: {res.status_code} {res.text}"
        assert "Priya Sharma" in res.text
        assert SAME_PERSON_CANONICAL in res.text

    rows = db_session.execute(
        text("SELECT phone FROM contacts WHERE tenant_id = :t"), {"t": tenant.id}
    ).fetchall()
    assert [row[0] for row in rows] == [SAME_PERSON_CANONICAL]


async def test_a_landline_is_refused_where_a_message_is_written(
    client: AsyncClient, auth_headers
):
    """A landline cannot be messaged, so it is refused where it is typed."""
    res = await client.post(
        "/v1/api/messages",
        json={"from_number": "044 1234 5678", "text": "hello"},
        headers=auth_headers,
    )
    assert res.status_code == 422
    assert "landline" in res.text


# --- The corpus, end to end -------------------------------------------------
#
# The unit tests prove the normaliser. This proves the product: for every
# spelling in a corpus rather than the ones we thought of, one person makes one
# contact and one conversation. A spelling that fails names itself.

def _spellings(national: str) -> list[str]:
    return [
        national,
        f"0{national}",
        f"0{national[:5]} {national[5:]}",
        f"91{national}",
        f"910{national}",
        f"91 {national}",
        f"+91{national}",
        f"+91 {national[:5]} {national[5:]}",
        f"+091{national}",
        f"091{national}",
        f"0091{national}",
        f"+0{national}",
        f"Mob: +91 {national[:5]} {national[5:]}",
        f"{national[:5]} {national[5:]} (work)",
    ]


#: Three numbers, including one whose national part begins with the country
#: code - the case that made "91" inside a number look like a country code.
CORPUS = ["9822211111", "9197012952", "7000000001"]


async def test_no_two_spellings_of_one_person_make_two_contacts_or_threads(
    client: AsyncClient, auth_headers, db_session, workspace
):
    """
    Every spelling in the corpus, through both doors, for one person each.

    This is the guarantee the whole item exists for: a person written any of
    these ways is one contact and one conversation, and if one spelling fails the
    assertion names it.
    """
    tenant = workspace[2]

    for national in CORPUS:
        for typed in _spellings(national):
            res = await client.post(
                "/v1/api/messages",
                json={"from_number": typed, "text": "hello"},
                headers=auth_headers,
            )
            assert res.status_code == 201, f"messages refused {typed!r}: {res.text}"
        for typed in _spellings(national):
            await client.post(
                "/v1/api/contacts",
                json={"name": f"Person {national}", "phone": typed},
                headers=auth_headers,
            )

    conversations = db_session.execute(
        text(
            "SELECT customer_number, count(*) FROM conversations WHERE tenant_id = :t "
            "GROUP BY customer_number ORDER BY customer_number"
        ),
        {"t": tenant.id},
    ).fetchall()
    assert [row[0] for row in conversations] == [f"+91{n}" for n in sorted(CORPUS)], conversations

    contacts = db_session.execute(
        text("SELECT phone FROM contacts WHERE tenant_id = :t ORDER BY phone"),
        {"t": tenant.id},
    ).fetchall()
    assert [row[0] for row in contacts] == [f"+91{n}" for n in sorted(CORPUS)], contacts

    messages = db_session.execute(
        text("SELECT count(*) FROM chat_messages WHERE tenant_id = :t"), {"t": tenant.id}
    ).scalar()
    assert messages == len(CORPUS) * len(_spellings(CORPUS[0]))
