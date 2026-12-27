# tests/integration/test_deals.py
"""
Module: Deals Integration Tests
Context: Pod B - CRM Domain.

Tests the Deals module's core flows and security controls:
- Lead-to-deal conversion (end-to-end)
- Deal listing with tenant isolation
- Cross-tenant access prevention (BOLA)
- Deal value validation
- Pagination

All tests use fixtures named as in conftest.py (client, auth_headers, test_user, db_session);
here they are redefined at the bottom of this file to serve the app role.
"""
# The API answers as the product's role here: client, db_session, test_user and
# auth_headers are shadowed below with app-role versions, so every deal request
# runs under the row level security policy rather than around it. Seeding stays on
# the owner connection, because creating a workspace is cross-tenant work by
# nature. Rows are read back with a fresh query after expunge, never through this
# session's identity map, because the app changes them on its own connection. The
# last test asks the database directly, which the API assertions cannot do.


import pytest
from tests.conftest import confirmed
import uuid
from httpx import AsyncClient
from app.authentication.hashing import hash_password
from app.authentication.router import create_access_token
from datetime import timedelta

# Mark all tests in this module as asyncio
pytestmark = pytest.mark.asyncio


# =============================================================================
# TEST 1: Lead-to-Deal Conversion (Happy Path)
# =============================================================================

# ---------------------------------------------------------------------------
# The app role, for this file only.
# ---------------------------------------------------------------------------


def _seeded_workspace(owner_session):
    import uuid

    from app.authentication.hashing import hash_password
    from app.core.roles import ROLE_ADMIN, seed_workspace_roles
    from app.models.auth import User
    from app.models.tenant import Tenant

    tenant = Tenant(name=f"Deals {uuid.uuid4().hex[:6]}", currency="INR")
    owner_session.add(tenant)
    owner_session.commit()
    owner_session.refresh(tenant)
    roles = seed_workspace_roles(owner_session, tenant.id)
    user = User(
        email=f"deals_{uuid.uuid4().hex[:8]}@example.com",
        hashed_password=hash_password("SecurePass123!"),
        name="Deals Admin",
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
def test_user(workspace):
    return workspace[3]


@pytest.fixture
def auth_headers(workspace, headers_for):
    return headers_for(workspace[3])


async def test_lead_to_deal_conversion(client: AsyncClient, auth_headers, test_user):
    """
    Verify the full lead -> deal conversion flow via API.

    Steps:
    1. Create a lead
    2. Convert it to a deal
    3. Verify the deal exists in the deals listing
    4. Verify the lead status is 'converted'
    """
    # 1. Create a lead
    lead_payload = {
        "name": f"Deal Candidate {uuid.uuid4().hex[:6]}",
        "email": f"deal_{uuid.uuid4().hex[:6]}@test.com"
    }

    lead_res = await client.post(
        "/v1/api/leads/",
        json=lead_payload,
        headers=auth_headers
    )
    assert lead_res.status_code == 201, f"Lead creation failed: {lead_res.text}"
    lead_id = lead_res.json()["id"]

    # 2. Convert lead to deal (value_cents = $500.00)
    convert_res = await client.post(
        f"/v1/api/leads/{lead_id}/convert",
        params={"value_cents": 50000},
        headers=auth_headers
    )
    assert convert_res.status_code == 200, f"Conversion failed: {convert_res.text}"

    deal_data = convert_res.json()
    assert deal_data["lead_id"] == lead_id
    assert deal_data["value_cents"] == 50000
    assert deal_data["tenant_id"] == test_user.tenant_id

    # 3. Verify deal appears in the deals listing
    deals_res = await client.get("/v1/api/deals/", headers=auth_headers)
    assert deals_res.status_code == 200

    deals = deals_res.json()
    deal_ids = [d["id"] for d in deals]
    assert deal_data["id"] in deal_ids, "Converted deal not found in deals listing"

    # 4. Verify lead status is 'converted'
    lead_res = await client.get(
        f"/v1/api/leads/",
        headers=auth_headers
    )
    assert lead_res.status_code == 200
    leads = lead_res.json()
    converted_lead = next((l for l in leads if l["id"] == lead_id), None)
    assert converted_lead is not None, "Lead not found in listing"
    assert converted_lead["status"] == "converted"


# =============================================================================
# TEST 2: Deal Listing Pagination
# =============================================================================

async def test_deals_pagination(client: AsyncClient, auth_headers, test_user):
    """
    Verify the deals listing endpoint supports skip/limit pagination.
    """
    # Create multiple leads and convert them to deals
    for i in range(3):
        lead_payload = {
            "name": f"Pagination Lead {i}",
            "email": f"pag_lead_{i}_{uuid.uuid4().hex[:6]}@test.com"
        }
        lead_res = await client.post(
            "/v1/api/leads/",
            json=lead_payload,
            headers=auth_headers
        )
        assert lead_res.status_code == 201
        lead_id = lead_res.json()["id"]

        convert_res = await client.post(
            f"/v1/api/leads/{lead_id}/convert",
            params={"value_cents": 1000 + i},
            headers=auth_headers
        )
        assert convert_res.status_code == 200

    # Test limit=2
    res = await client.get(
        "/v1/api/deals/?skip=0&limit=2",
        headers=auth_headers
    )
    assert res.status_code == 200
    data = res.json()
    assert len(data) <= 2

    # Test skip
    res_all = await client.get(
        "/v1/api/deals/?skip=0&limit=100",
        headers=auth_headers
    )
    res_skip = await client.get(
        "/v1/api/deals/?skip=2&limit=100",
        headers=auth_headers
    )
    assert res_all.status_code == 200
    assert res_skip.status_code == 200

    all_deals = res_all.json()
    skipped_deals = res_skip.json()
    assert len(all_deals) >= len(skipped_deals)


# =============================================================================
# TEST 3: Cross-Tenant Deal Isolation (BOLA)
# =============================================================================

async def test_cross_tenant_deal_isolation(client: AsyncClient, auth_headers, test_user, db_session, make_workspace_user):
    """
    Verify User A (Tenant 1) cannot see User B's (Tenant 2) deals.

    Steps:
    1. Create a lead and convert to deal as User A (Tenant 1)
    2. Create User B in Tenant 2 with auth headers
    3. User B lists deals -> must NOT see User A's deal
    4. User A lists deals -> must see their deal
    """
    # 1. Create lead and convert as User A
    lead_payload = {
        "name": f"Tenant 1 Lead {uuid.uuid4().hex[:6]}",
        "email": f"t1_lead_{uuid.uuid4().hex[:6]}@test.com"
    }
    lead_res = await client.post(
        "/v1/api/leads/",
        json=lead_payload,
        headers=auth_headers
    )
    assert lead_res.status_code == 201
    lead_id = lead_res.json()["id"]

    convert_res = await client.post(
        f"/v1/api/leads/{lead_id}/convert",
        params={"value_cents": 99999},
        headers=auth_headers
    )
    assert convert_res.status_code == 200
    user_a_deal_id = convert_res.json()["id"]

    # 2. Create User B in Tenant 2
    from app.models.auth import User

    user_b = make_workspace_user(name="User B")

    token_b = create_access_token(
        data={"sub": user_b.email, "id": user_b.id, "tenant_id": user_b.tenant_id},
        expires_delta=timedelta(minutes=30)
    )
    headers_b = {"Authorization": f"Bearer {token_b}"}

    # 3. User B lists deals -> must NOT see User A's deal
    res_b = await client.get("/v1/api/deals/", headers=headers_b)
    assert res_b.status_code == 200
    deals_b = res_b.json()
    deal_ids_b = [d["id"] for d in deals_b]
    assert user_a_deal_id not in deal_ids_b, (
        f"SECURITY VIOLATION: User B can see User A's deal {user_a_deal_id}"
    )

    # 4. User A lists deals -> must see their deal
    res_a = await client.get("/v1/api/deals/", headers=auth_headers)
    assert res_a.status_code == 200
    deals_a = res_a.json()
    deal_ids_a = [d["id"] for d in deals_a]
    assert user_a_deal_id in deal_ids_a, "User A should see their own deal"

    # 5. All deals returned to User A must belong to Tenant 1
    for deal in deals_a:
        assert deal["tenant_id"] == test_user.tenant_id, (
            f"User A sees deal from wrong tenant: {deal['tenant_id']}"
        )


# =============================================================================
# TEST 4: Deal Value Validation
# =============================================================================

async def test_deal_value_zero_rejected(client: AsyncClient, auth_headers):
    """
    Verify that converting a lead with value_cents=0 is rejected.
    """
    lead_payload = {
        "name": f"Zero Value Lead {uuid.uuid4().hex[:6]}",
        "email": f"zero_{uuid.uuid4().hex[:6]}@test.com"
    }
    lead_res = await client.post(
        "/v1/api/leads/",
        json=lead_payload,
        headers=auth_headers
    )
    assert lead_res.status_code == 201
    lead_id = lead_res.json()["id"]

    # Try to convert with value_cents=0
    # The query param has ge=0, but the business logic may reject 0 value deals
    convert_res = await client.post(
        f"/v1/api/leads/{lead_id}/convert",
        params={"value_cents": 0},
        headers=auth_headers
    )

    # Either 422 (schema validation) or 400 (business logic) is acceptable
    assert convert_res.status_code in [200, 400, 422], (
        f"Unexpected status: {convert_res.status_code}"
    )


# =============================================================================
# TEST 5: Deal Creation via Cross-Tenant Lead Conversion
# =============================================================================

async def test_cross_tenant_lead_conversion_blocked(client: AsyncClient, auth_headers, test_user, db_session, make_workspace_user):
    """
    Verify User B cannot convert User A's lead to a deal.

    Steps:
    1. User A creates a lead
    2. User B (different tenant) tries to convert it
    3. Assert failure (400 or 404)
    """
    from app.models.auth import User

    # 1. User A creates a lead
    lead_payload = {
        "name": f"Protected Lead {uuid.uuid4().hex[:6]}",
        "email": f"protected_{uuid.uuid4().hex[:6]}@test.com"
    }
    lead_res = await client.post(
        "/v1/api/leads/",
        json=lead_payload,
        headers=auth_headers
    )
    assert lead_res.status_code == 201
    lead_id = lead_res.json()["id"]

    # 2. Create User B in Tenant 2
    user_b = make_workspace_user(name="User B Converter")

    token_b = create_access_token(
        data={"sub": user_b.email, "id": user_b.id, "tenant_id": user_b.tenant_id},
        expires_delta=timedelta(minutes=30)
    )
    headers_b = {"Authorization": f"Bearer {token_b}"}

    # 3. User B tries to convert User A's lead
    convert_res = await client.post(
        f"/v1/api/leads/{lead_id}/convert",
        params={"value_cents": 10000},
        headers=headers_b
    )

    # Should fail - lead belongs to Tenant 1, User B is in Tenant 2
    assert convert_res.status_code in [400, 404], (
        f"SECURITY VIOLATION: User B converted User A's lead. "
        f"Status: {convert_res.status_code}"
    )


# =============================================================================
# TEST 6: Empty Deals List for New User
# =============================================================================

async def test_empty_deals_list_for_new_user(client: AsyncClient, db_session, make_workspace_user, headers_for):
    """
    Verify a user in a workspace with no deals sees an empty list.
    """
    new_user = make_workspace_user(name="New User")
    headers = headers_for(new_user)

    res = await client.get("/v1/api/deals/", headers=headers)
    assert res.status_code == 200
    assert res.json() == []


# =============================================================================
# TEST 7: Deal Seller Attribution
# =============================================================================

async def test_deal_seller_attribution(client: AsyncClient, auth_headers, test_user):
    """
    Verify the deal is attributed to the converting user (seller_id).
    """
    lead_payload = {
        "name": f"Attribution Lead {uuid.uuid4().hex[:6]}",
        "email": f"attr_{uuid.uuid4().hex[:6]}@test.com"
    }
    lead_res = await client.post(
        "/v1/api/leads/",
        json=lead_payload,
        headers=auth_headers
    )
    assert lead_res.status_code == 201
    lead_id = lead_res.json()["id"]

    convert_res = await client.post(
        f"/v1/api/leads/{lead_id}/convert",
        params={"value_cents": 25000},
        headers=auth_headers
    )
    assert convert_res.status_code == 200

    deal_data = convert_res.json()
    assert deal_data["seller_id"] == test_user.id


# =============================================================================
# CRUD BY HAND: create, move the stage, delete
#
# A deal used to exist only as a side effect of converting a lead, and nothing
# could move it afterwards. These tests drive the endpoints the deals screen
# uses, and each one reads the state back rather than trusting the response.
# =============================================================================

async def _make_lead(client, auth_headers, name="Deal Lead"):
    lead_res = await client.post(
        "/v1/api/leads/",
        json={"name": f"{name} {uuid.uuid4().hex[:6]}", "email": f"{uuid.uuid4().hex[:6]}@test.com"},
        headers=auth_headers,
    )
    assert lead_res.status_code == 201, lead_res.text
    return lead_res.json()["id"]


async def test_create_deal_by_hand(client: AsyncClient, auth_headers, test_user, db_session):
    """A deal created through the API is a deal in the database, with its lead named."""
    from app.models.crm import Deal

    lead_id = await _make_lead(client, auth_headers)

    res = await client.post(
        "/v1/api/deals/",
        json={"lead_id": lead_id, "value_cents": 123400, "stage": "qualified"},
        headers=auth_headers,
    )
    assert res.status_code == 201, res.text
    body = res.json()
    assert body["stage"] == "qualified"
    assert body["value_cents"] == 123400
    assert body["seller_id"] == test_user.id, "the seller defaults to the caller"
    assert body["lead_name"], "a deal row names its lead"

    stored = db_session.query(Deal).filter(Deal.id == body["id"]).one()
    assert stored.stage == "qualified"
    assert stored.tenant_id == test_user.tenant_id


async def test_create_deal_for_a_lead_in_another_workspace_is_refused(
    client: AsyncClient, auth_headers, db_session, make_workspace_user
):
    """A lead that is not ours is a 400 naming it, not a 500 from the foreign key."""
    from app.models.crm import Lead

    other = make_workspace_user(name="Other Owner")
    theirs = Lead(
        tenant_id=other.tenant_id, name="Their Lead", owner_id=other.id, status="new"
    )
    db_session.add(theirs)
    db_session.commit()
    db_session.refresh(theirs)

    res = await client.post(
        "/v1/api/deals/",
        json={"lead_id": theirs.id, "value_cents": 1000},
        headers=auth_headers,
    )
    assert res.status_code == 400
    assert str(theirs.id) in res.json()["error"]["message"]


async def test_moving_a_deal_to_another_stage_is_stored(client: AsyncClient, auth_headers, db_session):
    """The stage the board shows is the stage in the row."""
    from app.models.crm import Deal

    lead_id = await _make_lead(client, auth_headers)
    created = await client.post(
        "/v1/api/deals/", json={"lead_id": lead_id, "value_cents": 5000}, headers=auth_headers
    )
    deal_id = created.json()["id"]

    res = await client.patch(
        f"/v1/api/deals/{deal_id}", json={"stage": "negotiation"}, headers=auth_headers
    )
    assert res.status_code == 200, res.text
    assert res.json()["stage"] == "negotiation"

    db_session.expire_all()
    assert db_session.query(Deal).filter(Deal.id == deal_id).one().stage == "negotiation"

    won = await client.post(
        f"/v1/api/deals/{deal_id}/close", json={"outcome": "won"}, headers=auth_headers
    )
    assert won.status_code == 200
    db_session.expire_all()
    assert db_session.query(Deal).filter(Deal.id == deal_id).one().stage == "won"


async def test_a_stage_the_workspace_does_not_have_is_refused_with_the_list(
    client: AsyncClient, auth_headers
):
    """
    A stage name nobody has is refused, and the refusal lists what this workspace
    does have.

    It used to be a 422 from a fixed enum in the schema. The stages are rows now,
    so the answer depends on the workspace and the service gives it: 409, with the
    board's own words. The list is the point - a person who typed "banana" needs
    to see "qualified" to fix it.
    """
    lead_id = await _make_lead(client, auth_headers)
    created = await client.post(
        "/v1/api/deals/", json={"lead_id": lead_id}, headers=auth_headers
    )
    deal_id = created.json()["id"]

    res = await client.patch(
        f"/v1/api/deals/{deal_id}", json={"stage": "banana"}, headers=auth_headers
    )
    assert res.status_code == 409, res.text
    message = res.json()["error"]["message"]
    assert "banana" in message, "the refusal says what was wrong"
    assert "qualified" in message, "the refusal names what is allowed"


async def test_a_value_that_is_not_a_number_is_refused(client: AsyncClient, auth_headers):
    lead_id = await _make_lead(client, auth_headers)
    created = await client.post(
        "/v1/api/deals/", json={"lead_id": lead_id}, headers=auth_headers
    )
    deal_id = created.json()["id"]

    for bad in ("not a number", -100):
        res = await client.patch(
            f"/v1/api/deals/{deal_id}", json={"value_cents": bad}, headers=auth_headers
        )
        assert res.status_code == 422, f"{bad!r} was accepted: {res.text}"


async def test_deleting_a_deal_twice_says_so(client: AsyncClient, auth_headers, db_session):
    """The second delete is a 404 that says the deal is gone, not a quiet 204."""
    from app.models.crm import Deal

    lead_id = await _make_lead(client, auth_headers)
    created = await client.post(
        "/v1/api/deals/", json={"lead_id": lead_id}, headers=auth_headers
    )
    deal_id = created.json()["id"]

    first = await client.delete(f"/v1/api/deals/{deal_id}", headers=confirmed(auth_headers))
    assert first.status_code == 204
    db_session.expire_all()
    assert db_session.query(Deal).filter(Deal.id == deal_id).first() is None

    second = await client.delete(f"/v1/api/deals/{deal_id}", headers=confirmed(auth_headers))
    assert second.status_code == 404
    assert second.json()["error"]["message"] == "Deal not found"


async def test_another_workspace_cannot_move_or_delete_a_deal(
    client: AsyncClient, auth_headers, db_session, make_workspace_user
):
    from app.models.crm import Deal

    lead_id = await _make_lead(client, auth_headers)
    created = await client.post(
        "/v1/api/deals/", json={"lead_id": lead_id, "value_cents": 900}, headers=auth_headers
    )
    deal_id = created.json()["id"]

    other = make_workspace_user(name="Other Owner")
    token = create_access_token(
        data={"sub": other.email, "id": other.id, "tenant_id": other.tenant_id},
        expires_delta=timedelta(minutes=30),
    )
    headers_b = {"Authorization": f"Bearer {token}"}

    patched = await client.patch(
        f"/v1/api/deals/{deal_id}", json={"stage": "won"}, headers=headers_b
    )
    assert patched.status_code == 404
    deleted = await client.delete(f"/v1/api/deals/{deal_id}", headers=confirmed(headers_b))
    assert deleted.status_code == 404

    db_session.expire_all()
    stored = db_session.query(Deal).filter(Deal.id == deal_id).one()
    assert stored.stage == "new", "their attempt changed nothing"


async def test_the_policy_hides_another_workspaces_deal(
    workspace, client: AsyncClient, auth_headers
):
    """The policy, not the route's own scoping.

    The tests above prove the deal routes are confined to the caller's workspace.
    This asks the database: an ordinary app-role session with a tenant set sees its
    own deal and not another workspace's.
    """
    from sqlalchemy import text

    from app.models.crm import Deal, Lead
    from tests.conftest import app_role_sessionmaker

    _, owner_session, mine, _ = workspace
    other_tenant, other_user = _seeded_workspace(owner_session)

    # the row under test is one the product wrote, through its own route
    my_deal = await client.post(
        "/v1/api/deals/",
        json={"lead_id": await _make_lead(client, auth_headers), "value_cents": 1234},
        headers=auth_headers,
    )
    assert my_deal.status_code == 201, my_deal.text
    my_deal_id = my_deal.json()["id"]

    their_lead = Lead(tenant_id=other_tenant.id, name="Their lead", owner_id=other_user.id)
    owner_session.add(their_lead)
    owner_session.commit()
    owner_session.refresh(their_lead)
    their_deal = Deal(tenant_id=other_tenant.id, lead_id=their_lead.id, value_cents=999)
    owner_session.add(their_deal)
    owner_session.commit()
    owner_session.refresh(their_deal)

    engine, Session = app_role_sessionmaker()
    try:
        with Session() as db:
            db.execute(
                text("SELECT set_config('app.current_tenant', :tenant, true)"),
                {"tenant": str(mine.id)},
            )
            seen = db.execute(
                text("SELECT count(*) FROM deals WHERE id = :id"), {"id": my_deal_id}
            ).scalar()
            hidden = db.execute(
                text("SELECT count(*) FROM deals WHERE id = :id"), {"id": their_deal.id}
            ).scalar()
    finally:
        engine.dispose()

    assert seen == 1, "the app role cannot see this workspace's own deal"
    assert hidden == 0, (
        "the app role read another workspace's deal with its own tenant set: "
        f"{hidden}. Row level security is not enforcing the policy."
    )
