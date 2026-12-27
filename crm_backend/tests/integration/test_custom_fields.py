# tests/integration/test_custom_fields.py
"""
The fields a workspace defines, and the values it records under them.

The class this guards: a value accepted under a key nobody defined, or under a
definition whose type it does not fit. Either one makes the column a bag of
strings, and every list, export and segment that reads it starts guessing.

Each refusal names the field, because "invalid value" leaves somebody comparing
types by hand.
"""
import pytest

from app.core.roles import ROLE_ADMIN, ROLE_MEMBER, ROLE_VIEWER
from app.models.crm import Contact

pytestmark = pytest.mark.asyncio


@pytest.fixture
def workspace(test_workspace):
    tenant, _roles = test_workspace
    return tenant


@pytest.fixture
def member(make_workspace_user, workspace):
    return make_workspace_user(role=ROLE_MEMBER, tenant_id=workspace.id, name="Member")


async def _define(client, headers, **overrides):
    body = {
        "entity": "contact",
        "key": "budget",
        "label": "Budget",
        "field_type": "number",
        **overrides,
    }
    response = await client.post("/v1/api/custom-fields", json=body, headers=headers)
    return response


def _contact(db_session, workspace, user, email="asha@example.com"):
    row = Contact(tenant_id=workspace.id, name="Asha", email=email, owner_id=user.id)
    db_session.add(row)
    db_session.commit()
    db_session.refresh(row)
    return row


async def test_a_value_that_does_not_fit_is_refused_and_names_the_field(
    client, headers_for, member, workspace, db_session
):
    headers = headers_for(member)
    defined = await _define(client, headers)
    assert defined.status_code == 201, defined.text
    contact = _contact(db_session, workspace, member)

    refused = await client.put(
        f"/v1/api/custom-fields/values/contact/{contact.id}",
        json={"values": {"budget": "about fifty thousand"}},
        headers=headers,
    )
    assert refused.status_code == 422, refused.text
    assert "Budget" in refused.json()["detail"]

    db_session.expire_all()
    row = db_session.query(Contact).filter(Contact.id == contact.id).one()
    assert not (row.custom_fields or {})


async def test_a_key_nobody_defined_is_refused(
    client, headers_for, member, workspace, db_session
):
    headers = headers_for(member)
    contact = _contact(db_session, workspace, member)

    refused = await client.put(
        f"/v1/api/custom-fields/values/contact/{contact.id}",
        json={"values": {"favourite_colour": "green"}},
        headers=headers,
    )
    assert refused.status_code == 422, refused.text
    assert "favourite_colour" in refused.json()["detail"]


async def test_a_select_only_takes_its_choices(client, headers_for, member, workspace, db_session):
    headers = headers_for(member)
    defined = await _define(
        client, headers, key="tier", label="Tier", field_type="select", options=["gold", "silver"]
    )
    assert defined.status_code == 201, defined.text
    contact = _contact(db_session, workspace, member)

    refused = await client.put(
        f"/v1/api/custom-fields/values/contact/{contact.id}",
        json={"values": {"tier": "bronze"}},
        headers=headers,
    )
    assert refused.status_code == 422, refused.text
    assert "Tier" in refused.json()["detail"]

    accepted = await client.put(
        f"/v1/api/custom-fields/values/contact/{contact.id}",
        json={"values": {"tier": "gold"}},
        headers=headers,
    )
    assert accepted.status_code == 200, accepted.text
    assert accepted.json()["custom_fields"] == {"tier": "gold"}


async def test_a_partial_update_keeps_the_values_it_does_not_mention(
    client, headers_for, member, workspace, db_session
):
    """A form that shows three fields must not delete the fourth somebody else filled in."""
    headers = headers_for(member)
    await _define(client, headers)
    await _define(client, headers, key="region", label="Region", field_type="text")
    contact = _contact(db_session, workspace, member)

    first = await client.put(
        f"/v1/api/custom-fields/values/contact/{contact.id}",
        json={"values": {"budget": 50000, "region": "south"}},
        headers=headers,
    )
    assert first.status_code == 200, first.text

    second = await client.put(
        f"/v1/api/custom-fields/values/contact/{contact.id}",
        json={"values": {"region": "north"}},
        headers=headers,
    )
    assert second.json()["custom_fields"] == {"budget": 50000, "region": "north"}


async def test_a_required_field_cannot_be_left_out(
    client, headers_for, member, workspace, db_session
):
    headers = headers_for(member)
    await _define(client, headers, key="gstin", label="GSTIN", field_type="text", required=True)
    contact = _contact(db_session, workspace, member)

    refused = await client.put(
        f"/v1/api/custom-fields/values/contact/{contact.id}",
        json={"values": {}},
        headers=headers,
    )
    assert refused.status_code == 422, refused.text
    assert "GSTIN" in refused.json()["detail"]


async def test_one_key_per_record_type_and_a_deleted_field_can_come_back(
    client, headers_for, member
):
    headers = headers_for(member)
    first = await _define(client, headers)
    assert first.status_code == 201, first.text

    again = await _define(client, headers)
    assert again.status_code == 409, again.text

    removed = await client.delete(f"/v1/api/custom-fields/{first.json()['id']}", headers=headers)
    assert removed.status_code == 200, removed.text

    redefined = await _define(client, headers)
    assert redefined.status_code == 201, redefined.text


async def test_a_viewer_reads_the_fields_and_defines_nothing(
    client, headers_for, make_workspace_user, member, workspace
):
    viewer = make_workspace_user(role=ROLE_VIEWER, tenant_id=workspace.id, name="Viewer")
    await _define(client, headers_for(member))

    listed = await client.get("/v1/api/custom-fields?entity=contact", headers=headers_for(viewer))
    assert listed.status_code == 200, listed.text
    assert [row["key"] for row in listed.json()] == ["budget"]

    refused = await _define(
        client, headers_for(viewer), key="region", label="Region", field_type="text"
    )
    assert refused.status_code == 403, refused.text


async def test_another_workspaces_record_and_fields_are_not_reachable(
    client, headers_for, make_workspace_user, member, workspace, db_session
):
    """A stranger's contact id answers like a made-up one, and their vocabulary is not visible."""
    headers = headers_for(member)
    await _define(client, headers)
    contact = _contact(db_session, workspace, member)

    stranger = make_workspace_user(role=ROLE_ADMIN, name="Stranger")
    stranger_headers = headers_for(stranger)

    foreign = await client.put(
        f"/v1/api/custom-fields/values/contact/{contact.id}",
        json={"values": {"budget": 10}},
        headers=stranger_headers,
    )
    made_up = await client.put(
        "/v1/api/custom-fields/values/contact/999999",
        json={"values": {"budget": 10}},
        headers=stranger_headers,
    )
    assert foreign.status_code == made_up.status_code == 404
    assert foreign.json()["detail"] == made_up.json()["detail"]

    # The workspace that defined "budget" still sees it; the stranger does not.
    listed = await client.get("/v1/api/custom-fields", headers=stranger_headers)
    assert listed.status_code == 200, listed.text
    assert listed.json() == []


async def test_a_definition_belongs_to_the_workspace_that_made_it(
    client, headers_for, make_workspace_user, member, workspace
):
    """Deleting another workspace's field answers like deleting one that never existed."""
    created = await _define(client, headers_for(member))
    stranger = make_workspace_user(role=ROLE_ADMIN, name="Stranger")

    refused = await client.delete(
        f"/v1/api/custom-fields/{created.json()['id']}", headers=headers_for(stranger)
    )
    made_up = await client.delete("/v1/api/custom-fields/999999", headers=headers_for(stranger))
    assert refused.status_code == made_up.status_code == 404
    assert refused.json()["detail"] == made_up.json()["detail"]
