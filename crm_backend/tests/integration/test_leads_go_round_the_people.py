# tests/integration/test_leads_go_round_the_people.py
"""
A new lead goes to the next person, not to whoever typed it in.

Three things this has to be true of. The rotation has to actually rotate, in a
fixed order, and wrap. It has to stop when the workspace turns it off, leaving
the lead with its creator. And it must never pick a person from another
workspace, which is the failure that would hand one customer's enquiry to another
customer's staff.
"""

import uuid

import pytest

from app import models

pytestmark = pytest.mark.asyncio

LEADS = "/v1/api/leads/"


async def _workspace(seed, name, people=3, round_robin=True):
    from app.authentication import hashing
    from app.core.roles import seed_workspace_roles

    tenant = models.Tenant(name=f"{name} {uuid.uuid4().hex[:4]}", round_robin_leads=round_robin)
    seed.add(tenant)
    seed.commit()
    seed.refresh(tenant)
    roles = seed_workspace_roles(seed, tenant.id)
    users = []
    for index in range(people):
        user = models.User(
            email=f"rr_{uuid.uuid4().hex[:8]}@example.com",
            hashed_password=hashing.hash_password("a-passphrase-the-test-knows"),
            name=f"{name} Person {index}",
            tenant_id=tenant.id,
            role_id=roles["member"].id,
        )
        seed.add(user)
        seed.commit()
        seed.refresh(user)
        users.append(user)
    return tenant, users


async def test_the_rotation_visits_every_person_and_wraps(app_role_client, headers_for):
    client, seed = app_role_client
    tenant, people = await _workspace(seed, "Rotation", people=3)

    owners = []
    for index in range(4):
        res = await client.post(
            LEADS,
            headers=headers_for(people[0]),
            json={"name": f"Enquiry {index}", "phone": f"+9197{uuid.uuid4().int % 10**8:08d}"},
        )
        assert res.status_code == 201, res.text
        owners.append(res.json()["owner_id"])

    ordered = [person.id for person in people]
    assert owners == [ordered[0], ordered[1], ordered[2], ordered[0]], owners


async def test_switching_it_off_leaves_the_lead_with_its_creator(app_role_client, headers_for):
    client, seed = app_role_client
    _tenant, people = await _workspace(seed, "No Rotation", people=3, round_robin=False)

    res = await client.post(
        LEADS,
        headers=headers_for(people[1]),
        json={"name": "Stays Mine", "phone": "+919700000001"},
    )

    assert res.status_code == 201, res.text
    assert res.json()["owner_id"] == people[1].id


async def test_an_admin_can_turn_it_off_and_the_answer_says_so(app_role_client, headers_for):
    client, seed = app_role_client
    tenant, people = await _workspace(seed, "Setting", people=2)

    admin = people[0]
    seed.query(models.User).filter(models.User.id == admin.id).update(
        {"role_id": seed.query(models.Role).filter(models.Role.tenant_id == tenant.id, models.Role.name == "admin").one().id}
    )
    seed.commit()

    res = await client.patch(
        f"/v1/api/tenants/{tenant.id}", headers=headers_for(admin), json={"round_robin_leads": False}
    )
    assert res.status_code == 200, res.text
    assert res.json()["round_robin_leads"] is False

    seed.expire_all()
    assert seed.query(models.Tenant).filter_by(id=tenant.id).one().round_robin_leads is False


async def test_a_member_cannot_change_the_setting(app_role_client, headers_for):
    client, seed = app_role_client
    tenant, people = await _workspace(seed, "Member", people=2)

    res = await client.patch(
        f"/v1/api/tenants/{tenant.id}",
        headers=headers_for(people[0]),
        json={"round_robin_leads": False},
    )

    assert res.status_code == 403, res.text


async def test_the_rotation_never_picks_another_workspace_person(app_role_client, headers_for):
    client, seed = app_role_client
    mine, my_people = await _workspace(seed, "Mine", people=2)
    _other, other_people = await _workspace(seed, "Theirs", people=2)

    seen = set()
    for index in range(4):
        res = await client.post(
            LEADS,
            headers=headers_for(my_people[0]),
            json={"name": f"Mine {index}", "phone": f"+9196{uuid.uuid4().int % 10**8:08d}"},
        )
        assert res.status_code == 201, res.text
        seen.add(res.json()["owner_id"])

    assert seen <= {person.id for person in my_people}, seen
    assert not (seen & {person.id for person in other_people})
