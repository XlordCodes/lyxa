# A thread names its contact, or says it does not know the number
#
# The class this guards: the inbox showing a raw number where the workspace has
# a person. A thread arrives keyed on the number the customer wrote from; a
# contact is keyed on the number somebody typed. Those are the same person in
# two spellings, and the inbox printed the spelling it had. A rep reading a
# customer's message saw +919876543210 and had to go and look them up by hand.
#
# The match has to be the canonical one the rest of the product uses, not string
# equality: a contact saved without a country code and a thread that arrived
# with one are one person, and a lookup that asks for one spelling finds
# nothing and reports it as a stranger.

import uuid

import pytest
from httpx import AsyncClient
from sqlalchemy.orm import Session

from app.models.chat import Conversation
from app.models.crm import Contact
from app.models.tenant import Tenant

pytestmark = pytest.mark.asyncio


def _thread(db: Session, tenant_id: int, number: str) -> Conversation:
    conversation = Conversation(tenant_id=tenant_id, customer_number=number)
    db.add(conversation)
    db.commit()
    db.refresh(conversation)
    return conversation


def _contact(db: Session, tenant_id: int, name: str, phone: str) -> Contact:
    contact = Contact(
        tenant_id=tenant_id,
        name=name,
        email=f"c_{uuid.uuid4().hex[:6]}@example.com",
        phone=phone,
    )
    db.add(contact)
    db.commit()
    db.refresh(contact)
    return contact


async def test_a_thread_shows_the_name_of_the_contact_who_owns_the_number(
    client: AsyncClient, db_session: Session, make_workspace_user, headers_for
):
    me = make_workspace_user(role="admin")
    tenant = db_session.get(Tenant, me.tenant_id)
    contact = _contact(db_session, tenant.id, "Priya Raman", "+919876543210")
    _thread(db_session, tenant.id, "+919876543210")

    response = await client.get("/v1/api/inbox/conversations", headers=headers_for(me))

    assert response.status_code == 200, response.text
    row = next(r for r in response.json() if r["customer_number"] == "+919876543210")
    assert row["contact_id"] == contact.id
    assert row["contact_name"] == "Priya Raman"


async def test_a_contact_saved_without_a_country_code_is_the_same_person(
    client: AsyncClient, db_session: Session, make_workspace_user, headers_for
):
    # The thread arrived with a country code, the contact was typed without one.
    # String equality says these are two people; the canonical phone says one.
    me = make_workspace_user(role="admin")
    tenant = db_session.get(Tenant, me.tenant_id)
    contact = _contact(db_session, tenant.id, "Priya Raman", "9876543210")
    _thread(db_session, tenant.id, "+919876543210")

    response = await client.get("/v1/api/inbox/conversations", headers=headers_for(me))

    row = next(r for r in response.json() if r["customer_number"] == "+919876543210")
    assert row["contact_id"] == contact.id, response.text
    assert row["contact_name"] == "Priya Raman"


async def test_the_chat_list_names_the_contact_too(
    client: AsyncClient, db_session: Session, make_workspace_user, headers_for
):
    # The inbox reads two lists, and a name in one and a number in the other is
    # how a thread's heading and its row end up disagreeing.
    me = make_workspace_user(role="admin")
    tenant = db_session.get(Tenant, me.tenant_id)
    contact = _contact(db_session, tenant.id, "Priya Raman", "+919876543210")
    _thread(db_session, tenant.id, "+919876543210")

    response = await client.get("/v1/api/chat/conversations", headers=headers_for(me))

    assert response.status_code == 200, response.text
    row = next(r for r in response.json() if r["customer_number"] == "+919876543210")
    assert row["contact_id"] == contact.id
    assert row["contact_name"] == "Priya Raman"


async def test_a_number_nobody_owns_is_null_rather_than_blank(
    client: AsyncClient, db_session: Session, make_workspace_user, headers_for
):
    # Null is what the screen reads to offer adding them. An empty string would
    # render as a name that is blank, which reads as a broken record.
    me = make_workspace_user(role="admin")
    tenant = db_session.get(Tenant, me.tenant_id)
    _thread(db_session, tenant.id, "+919000000001")

    response = await client.get("/v1/api/inbox/conversations", headers=headers_for(me))

    row = next(r for r in response.json() if r["customer_number"] == "+919000000001")
    assert row["contact_id"] is None
    assert row["contact_name"] is None


async def test_another_workspaces_contact_is_not_the_name_on_this_thread(
    client: AsyncClient, db_session: Session, make_workspace_user, headers_for
):
    # Two workspaces may both talk to the same number. Neither may learn the
    # other's record from it.
    mine = make_workspace_user(role="admin")
    theirs = make_workspace_user(role="admin")
    _contact(db_session, theirs.tenant_id, "Their Customer", "+919876543210")
    _thread(db_session, db_session.get(Tenant, mine.tenant_id).id, "+919876543210")

    response = await client.get("/v1/api/inbox/conversations", headers=headers_for(mine))

    row = next(r for r in response.json() if r["customer_number"] == "+919876543210")
    assert row["contact_id"] is None
    assert row["contact_name"] is None
