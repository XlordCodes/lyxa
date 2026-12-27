# tests/integration/test_ai_context_resolution.py
"""
A name is a name because a record answers to it, not because it looks like one.

The user's words: "you cant expect the user to type the name with initials
anyways. the ai cant break the query down?" A stoplist of English words could
never resolve "PS", "Sharma" or a partial name; the database can.
"""

import pytest

from app.models.crm import Contact
from app.services.ai_context import contacts_named



@pytest.fixture
def priya(db_session, make_workspace_user):
    me = make_workspace_user()
    contact = Contact(tenant_id=me.tenant_id, name="Priya Sharma", phone="+919000000021", owner_id=me.id)
    db_session.add(contact)
    db_session.commit()
    db_session.refresh(contact)
    return me, contact


@pytest.mark.parametrize(
    "question",
    [
        "how is Priya doing?",
        "what about Sharma?",
        "and Priya Sharma?",
        "what about PS?",
    ],
)
def test_the_ways_a_person_types_a_name_all_find_the_customer(db_session, priya, question):
    me, contact = priya
    found = contacts_named(db_session, me.tenant_id, question)
    assert [row[0] for row in found] == [contact.id], f"{question!r} found {found}"


def test_a_word_nothing_answers_to_finds_nobody(db_session, priya):
    me, _ = priya
    assert contacts_named(db_session, me.tenant_id, "what about Ravi?") == []


def test_another_workspace_contact_with_the_same_name_is_not_found(db_session, priya, make_workspace_user):
    me, _ = priya
    other = make_workspace_user()
    db_session.add(Contact(tenant_id=other.tenant_id, name="Priya Sharma", phone="+919000000022", owner_id=other.id))
    db_session.commit()

    found = contacts_named(db_session, me.tenant_id, "and Priya Sharma?")
    assert len(found) == 1, f"Tenant scoping leaked another workspace's contact: {found}"


def test_a_stage_this_workspace_does_not_have_is_dropped_and_named(db_session, make_workspace_user):
    """
    A stage a tool call named has to be one this workspace has, and the answer says
    which one it left out.

    The stages are rows now, so the check is a lookup against the workspace rather
    than a tuple in the schema - which is why it moved from the pure parse step to
    the step that can see the database. "invented" is not on any board.
    """
    from app.services.ai_context import Carried, resolve

    me = make_workspace_user()
    kept = resolve(db_session, me.tenant_id, Carried(stages=("won", "invented")))
    assert kept.stages == ("won",), kept.stages
    assert any("stage" in reason for reason in kept.dropped), kept.dropped


def test_a_stage_this_workspace_renamed_is_still_recognised(db_session, make_workspace_user):
    """A workspace that calls "proposal" something else keeps the stage it renamed."""
    from app.services import deal_stages
    from app.services.ai_context import Carried, resolve

    me = make_workspace_user()
    row = deal_stages.stage_named(db_session, me.tenant_id, "proposal")
    row.name = "Site visit"
    db_session.commit()

    kept = resolve(db_session, me.tenant_id, Carried(stages=("Site visit",)))
    assert kept.stages == ("Site visit",), kept.stages
    assert not kept.dropped, kept.dropped
