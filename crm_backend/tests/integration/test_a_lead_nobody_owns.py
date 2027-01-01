# tests/integration/test_a_lead_nobody_owns.py
"""
Who owns a lead that nobody typed in.

The bug this replaces: the public capture form wrote a lead by hand and never
asked the rotation, so every enquiry from a form arrived unowned while the
workspace's setting said leads were being spread. The rule now lives in one
function every creation path calls, and these tests are about the three paths
that have nobody behind them, plus the state they can leave behind.

Unowned is a real state, not a gap: it is what a form leaves with auto-assign
off, and what any lead becomes when its owner leaves the workspace. So it is
also filterable, and the last test here is that filter.
"""

import uuid

import pytest

from app import models
from app.services import lead_capture

pytestmark = pytest.mark.asyncio

LEADS = "/v1/api/leads/"


async def _workspace(seed, name, people=3, round_robin=True, roles=None, away=(), out_of_pool=(), fallback=None):
    from app.authentication import hashing
    from app.core.roles import seed_workspace_roles

    tenant = models.Tenant(name=f"{name} {uuid.uuid4().hex[:4]}", round_robin_leads=round_robin)
    seed.add(tenant)
    seed.commit()
    seed.refresh(tenant)
    seeded_roles = seed_workspace_roles(seed, tenant.id)
    role_names = list(roles or [])
    users = []
    for index in range(people):
        role_name = role_names[index] if index < len(role_names) else "member"
        user = models.User(
            email=f"own_{uuid.uuid4().hex[:8]}@example.com",
            hashed_password=hashing.hash_password("a-passphrase-the-test-knows"),
            name=f"{name} Person {index}",
            tenant_id=tenant.id,
            role_id=seeded_roles[role_name].id,
            in_lead_pool=index not in out_of_pool,
            assignment_status="away" if index in away else "available",
        )
        seed.add(user)
        seed.commit()
        seed.refresh(user)
        users.append(user)
    return tenant, users


def _form_token(seed, tenant, user):
    form = lead_capture.ensure_form(seed, tenant.id, user.id)
    # A form is off until the workspace turns it on, and a submission to a form
    # that is off is answered cheerfully and stored nowhere - so a test about
    # who owns a form lead has to turn the form on first.
    form.enabled = True
    seed.commit()
    return form.token


async def test_a_form_submission_is_rotated_when_auto_assign_is_on(app_role_client):
    client, seed = app_role_client
    tenant, people = await _workspace(seed, "Form On", people=2)
    token = _form_token(seed, tenant, people[0])

    res = await client.post(f"/v1/api/capture/{token}", json={"name": "Form Enquiry", "phone": "+919800000001"})
    assert res.status_code == 200, res.text

    seed.expire_all()
    lead = (
        seed.query(models.Lead)
        .filter(models.Lead.tenant_id == tenant.id, models.Lead.name == "Form Enquiry")
        .one()
    )
    assert lead.owner_id in {person.id for person in people}, lead.owner_id


async def test_a_form_submission_is_left_unowned_when_auto_assign_is_off(app_role_client):
    client, seed = app_role_client
    tenant, people = await _workspace(seed, "Form Off", people=2, round_robin=False)
    token = _form_token(seed, tenant, people[0])

    res = await client.post(f"/v1/api/capture/{token}", json={"name": "Unowned Enquiry", "phone": "+919800000002"})
    assert res.status_code == 200, res.text

    seed.expire_all()
    lead = (
        seed.query(models.Lead)
        .filter(models.Lead.tenant_id == tenant.id, models.Lead.name == "Unowned Enquiry")
        .one()
    )
    assert lead.owner_id is None


async def test_an_import_rotates_row_by_row(app_role_client, headers_for):
    client, seed = app_role_client
    tenant, people = await _workspace(seed, "Import On", people=3)

    res = await client.post(
        "/v1/api/leads/bulk-import",
        headers=headers_for(people[0]),
        json={
            "leads": [
                {"name": f"Imported {index}", "phone": f"+9198{uuid.uuid4().int % 10**8:08d}"}
                for index in range(3)
            ],
            "consent_basis": "customer_provided",
        },
    )
    assert res.status_code == 201, res.text

    seed.expire_all()
    owners = [
        lead.owner_id
        for lead in seed.query(models.Lead)
        .filter(models.Lead.tenant_id == tenant.id)
        .order_by(models.Lead.id)
        .all()
    ]
    assert len(set(owners)) == 3, owners
    assert owners != [people[0].id] * 3, "every row went to the importer"


async def test_an_import_is_left_unowned_when_auto_assign_is_off(app_role_client, headers_for):
    client, seed = app_role_client
    tenant, people = await _workspace(seed, "Import Off", people=2, round_robin=False)

    res = await client.post(
        "/v1/api/leads/bulk-import",
        headers=headers_for(people[0]),
        json={
            "leads": [{"name": "Imported Alone", "phone": "+919800000003"}],
            "consent_basis": "customer_provided",
        },
    )
    assert res.status_code == 201, res.text

    seed.expire_all()
    lead = seed.query(models.Lead).filter(models.Lead.tenant_id == tenant.id).one()
    assert lead.owner_id is None


async def test_a_lead_a_person_types_stays_theirs_when_auto_assign_is_off(
    app_role_client, headers_for
):
    client, seed = app_role_client
    _tenant, people = await _workspace(seed, "Typed", people=2, round_robin=False)

    res = await client.post(
        LEADS,
        headers=headers_for(people[1]),
        json={"name": "Typed By Hand", "phone": "+919800000004"},
    )

    assert res.status_code == 201, res.text
    assert res.json()["owner_id"] == people[1].id


async def test_the_list_can_ask_for_the_leads_nobody_owns(app_role_client, headers_for):
    client, seed = app_role_client
    tenant, people = await _workspace(seed, "Filter", people=2, round_robin=False)

    owned = await client.post(
        LEADS, headers=headers_for(people[0]), json={"name": "Has Owner", "phone": "+919800000005"}
    )
    assert owned.status_code == 201, owned.text

    token = _form_token(seed, tenant, people[0])
    submitted = await client.post(
        f"/v1/api/capture/{token}", json={"name": "No Owner", "phone": "+919800000006"}
    )
    assert submitted.status_code == 200, submitted.text

    res = await client.get(f"{LEADS}?unowned=true", headers=headers_for(people[0]))
    assert res.status_code == 200, res.text
    names = [row["name"] for row in res.json()]
    assert names == ["No Owner"], names

    everything = await client.get(LEADS, headers=headers_for(people[0]))
    all_names = [row["name"] for row in everything.json()]
    assert "Has Owner" in all_names and "No Owner" in all_names


async def test_the_rotation_never_deals_to_a_viewer(app_role_client):
    """A viewer can read a lead and change nothing, so one is not handed a lead."""
    client, seed = app_role_client
    # The viewer is first by id on purpose: a rotation that deals by id alone
    # would pick them, so this test fails if the role filter goes missing.
    tenant, people = await _workspace(seed, "Viewer Skip", people=2, roles=["viewer", "admin"])
    token = _form_token(seed, tenant, people[0])

    res = await client.post(f"/v1/api/capture/{token}", json={"name": "Not For Viewers", "phone": "+919800000007"})
    assert res.status_code == 200, res.text

    seed.expire_all()
    lead = (
        seed.query(models.Lead)
        .filter(models.Lead.tenant_id == tenant.id, models.Lead.name == "Not For Viewers")
        .one()
    )
    assert lead.owner_id == people[1].id


async def test_somebody_left_out_of_the_pool_is_not_dealt_leads(app_role_client):
    """The pool is an admin's decision made once: out means out of the turn."""
    client, seed = app_role_client
    tenant, people = await _workspace(seed, "Pool", people=2, out_of_pool=(0,))
    token = _form_token(seed, tenant, people[0])

    for index in range(2):
        res = await client.post(
            f"/v1/api/capture/{token}",
            json={"name": f"Out Of Pool {index}", "phone": f"+91980000002{index}"},
        )
        assert res.status_code == 200, res.text

    seed.expire_all()
    owners = {
        lead.owner_id
        for lead in seed.query(models.Lead).filter(models.Lead.tenant_id == tenant.id).all()
    }
    assert owners == {people[1].id}, owners


async def test_somebody_who_is_away_is_skipped(app_role_client):
    """Away is the person's own temporary state, and the rotation honours it."""
    client, seed = app_role_client
    tenant, people = await _workspace(seed, "Away", people=2, away=(0,))
    token = _form_token(seed, tenant, people[0])

    res = await client.post(f"/v1/api/capture/{token}", json={"name": "While Away", "phone": "+919800000030"})
    assert res.status_code == 200, res.text

    seed.expire_all()
    lead = (
        seed.query(models.Lead)
        .filter(models.Lead.tenant_id == tenant.id, models.Lead.name == "While Away")
        .one()
    )
    assert lead.owner_id == people[1].id


async def test_the_fallback_owner_takes_it_when_nobody_is_available(app_role_client):
    """Nobody in the pool can act, so the workspace's named fallback gets it."""
    client, seed = app_role_client
    tenant, people = await _workspace(seed, "Fallback", people=3, away=(0, 1), out_of_pool=(0, 1))
    tenant.lead_assignment_fallback_user_id = people[2].id
    seed.commit()
    token = _form_token(seed, tenant, people[2])

    res = await client.post(f"/v1/api/capture/{token}", json={"name": "To The Fallback", "phone": "+919800000040"})
    assert res.status_code == 200, res.text

    seed.expire_all()
    lead = (
        seed.query(models.Lead)
        .filter(models.Lead.tenant_id == tenant.id, models.Lead.name == "To The Fallback")
        .one()
    )
    assert lead.owner_id == people[2].id


async def test_a_lead_is_left_unowned_when_the_fallback_is_away_too(app_role_client):
    """Nobody can act on it, so it says nobody has it instead of pretending."""
    client, seed = app_role_client
    tenant, people = await _workspace(seed, "Fallback Away", people=2, away=(0, 1), out_of_pool=(0,))
    tenant.lead_assignment_fallback_user_id = people[1].id
    seed.commit()
    token = _form_token(seed, tenant, people[0])

    res = await client.post(f"/v1/api/capture/{token}", json={"name": "Nobody Can", "phone": "+919800000050"})
    assert res.status_code == 200, res.text

    seed.expire_all()
    lead = (
        seed.query(models.Lead)
        .filter(models.Lead.tenant_id == tenant.id, models.Lead.name == "Nobody Can")
        .one()
    )
    assert lead.owner_id is None


async def test_a_member_can_say_they_are_away(app_role_client, headers_for):
    """Away is the person's own, because only they know they are on leave."""
    client, seed = app_role_client
    _tenant, people = await _workspace(seed, "Own Status", people=2)

    res = await client.patch(
        f"/v1/api/roles/users/{people[1].id}/assignment",
        headers=headers_for(people[1]),
        json={"status": "away"},
    )

    assert res.status_code == 200, res.text
    assert res.json()["status"] == "away"


async def test_a_member_cannot_change_who_the_rule_covers(app_role_client, headers_for):
    """The pool is an admin's decision, not something a member edits."""
    client, seed = app_role_client
    _tenant, people = await _workspace(seed, "Own Pool", people=2)

    res = await client.patch(
        f"/v1/api/roles/users/{people[1].id}/assignment",
        headers=headers_for(people[1]),
        json={"in_lead_pool": False},
    )

    assert res.status_code == 400, res.text
    assert "admin" in res.text.lower()


async def test_the_fallback_owner_must_be_in_this_workspace(app_role_client, headers_for):
    """An id from another workspace is not a person this workspace can name."""
    client, seed = app_role_client
    tenant, people = await _workspace(seed, "Fallback Guard", people=2, roles=["admin", "member"])
    _other_tenant, others = await _workspace(seed, "Somebody Else", people=1)

    res = await client.patch(
        f"/v1/api/tenants/{tenant.id}",
        headers=headers_for(people[0]),
        json={"lead_assignment_fallback_user_id": others[0].id},
    )

    assert res.status_code == 404, res.text


async def test_the_lead_says_who_assigned_it(app_role_client):
    """A person who never chose a lead should read who decided, on the lead."""
    client, seed = app_role_client
    tenant, people = await _workspace(seed, "Why Mine", people=2)
    token = _form_token(seed, tenant, people[0])

    res = await client.post(f"/v1/api/capture/{token}", json={"name": "Why Mine", "phone": "+919800000060"})
    assert res.status_code == 200, res.text

    seed.expire_all()
    lead = (
        seed.query(models.Lead)
        .filter(models.Lead.tenant_id == tenant.id, models.Lead.name == "Why Mine")
        .one()
    )
    line = (
        seed.query(models.Activity)
        .filter(models.Activity.lead_id == lead.id)
        .one()
    )
    assert "round robin" in line.body
    assert people[0].name in line.body


async def test_the_team_list_says_who_is_away_and_who_is_in_the_rotation(app_role_client, headers_for):
    """An admin can see both states on the member list, not guess at them."""
    client, seed = app_role_client
    _tenant, people = await _workspace(seed, "Team List", people=2, away=(1,), out_of_pool=(1,), roles=["admin", "member"])

    res = await client.get("/v1/api/auth/tenant/users", headers=headers_for(people[0]))

    assert res.status_code == 200, res.text
    rows = {row["id"]: row for row in res.json()}
    assert rows[people[0].id]["assignment_status"] == "available"
    assert rows[people[0].id]["in_lead_pool"] is True
    assert rows[people[1].id]["assignment_status"] == "away"
    assert rows[people[1].id]["in_lead_pool"] is False
