# tests/integration/test_a_closed_deal_is_finished.py
"""
A won or lost deal does not change, and every deal write is in the trail.

A won deal accepted a value change to 99,999.99 and a move back into the
negotiation column, and a lost deal accepted a flip to won at 1.00 - all 200, all
silent. Closing a deal ends it: reopening is its own action, audited as one.

The audit log had no Deal entity at all. A deal's history lived only on the lead
that produced it, so a deal created by hand had none, and a conversion recorded
the lead but not the deal it made.
"""
# The API answers as the product's role here: client, db_session, test_user and
# auth_headers are shadowed below with app-role versions, so closing, reopening
# and the refusals all run under the row level security policy. Seeding stays on
# the owner connection, because creating a workspace is cross-tenant work by
# nature. The audit rows are read back on that owner connection, after
# expire_all(), because the app writes them on its own connection. The last test
# asks the database directly, which the API assertions cannot do for it.


import uuid

import pytest
from httpx import AsyncClient
from sqlalchemy.orm import Session

from app.models.audit import AuditLog
from tests.stages import stage_id_for
from app.models.crm import Lead

pytestmark = pytest.mark.asyncio


def _lead(db: Session, tenant_id: int, owner_id: int) -> Lead:
    lead = Lead(
        tenant_id=tenant_id,
        name=f"Deal Buyer {uuid.uuid4().hex[:4]}",
        owner_id=owner_id,
        status="new",
    )
    db.add(lead)
    db.commit()
    db.refresh(lead)
    return lead


async def _deal(client: AsyncClient, headers: dict, lead_id: int, value_cents: int = 10000) -> dict:
    """A deal opened in the pipeline, then closed, which is how one gets closed."""
    response = await client.post(
        "/v1/api/deals/",
        json={"lead_id": lead_id, "value_cents": value_cents, "stage": "new"},
        headers=headers,
    )
    assert response.status_code in (200, 201), response.text
    return response.json()


async def _close(client: AsyncClient, headers: dict, deal_id: int, stage: str = "won") -> dict:
    """
    Closing is its own action, so this calls the close route.

    A lost close carries a reason because the route refuses one without: the
    dialog asks for it, and the rule is that a loss with nothing said is a row
    nobody can learn from.
    """
    payload = {"outcome": stage}
    if stage == "lost":
        payload["lost_reason"] = "Chose a competitor"
    response = await client.post(
        f"/v1/api/deals/{deal_id}/close", json=payload, headers=headers
    )
    assert response.status_code == 200, response.text
    return response.json()


def _read(client: AsyncClient, headers: dict, deal_id: int):
    """There is no single-deal GET: the list is filtered by lead."""
    return client.get("/v1/api/deals/", params={"lead_id": None}, headers=headers)


# ---------------------------------------------------------------------------
# The app role, for this file only.
# ---------------------------------------------------------------------------


def _seeded_workspace(owner_session):
    from app.authentication.hashing import hash_password
    from app.core.roles import ROLE_ADMIN, seed_workspace_roles
    from app.models.auth import User
    from app.models.tenant import Tenant

    tenant = Tenant(name=f"Closed {uuid.uuid4().hex[:6]}", currency="INR")
    owner_session.add(tenant)
    owner_session.commit()
    owner_session.refresh(tenant)
    roles = seed_workspace_roles(owner_session, tenant.id)
    user = User(
        email=f"closed_{uuid.uuid4().hex[:8]}@example.com",
        hashed_password=hash_password("SecurePass123!"),
        name="Closed Deal Admin",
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


async def test_a_won_deal_does_not_take_a_new_value(
    client: AsyncClient, auth_headers: dict, test_user, db_session: Session
):
    lead = _lead(db_session, test_user.tenant_id, test_user.id)
    deal = await _deal(client, auth_headers, lead.id)
    closed = await _close(client, auth_headers, deal["id"])

    refused = await client.patch(
        f"/v1/api/deals/{deal['id']}", json={"value_cents": 9999999}, headers=auth_headers
    )

    assert refused.status_code == 409, refused.text
    assert "no longer changes" in refused.json()["error"]["message"]
    from app.models.crm import Deal

    db_session.expire_all()
    assert db_session.get(Deal, deal["id"]).value_cents == closed["value_cents"]


async def test_a_won_deal_cannot_walk_back_a_stage(
    client: AsyncClient, auth_headers: dict, test_user, db_session: Session
):
    lead = _lead(db_session, test_user.tenant_id, test_user.id)
    deal = await _deal(client, auth_headers, lead.id)
    await _close(client, auth_headers, deal["id"])

    refused = await client.patch(
        f"/v1/api/deals/{deal['id']}", json={"stage": "negotiation"}, headers=auth_headers
    )

    assert refused.status_code == 409, refused.text
    from app.models.crm import Deal

    db_session.expire_all()
    assert db_session.get(Deal, deal["id"]).stage == "won"


async def test_a_lost_deal_cannot_be_flipped_to_won(
    client: AsyncClient, auth_headers: dict, test_user, db_session: Session
):
    lead = _lead(db_session, test_user.tenant_id, test_user.id)
    deal = await _deal(client, auth_headers, lead.id, value_cents=5000)
    await _close(client, auth_headers, deal["id"], stage="lost")

    refused = await client.patch(
        f"/v1/api/deals/{deal['id']}", json={"stage": "won", "value_cents": 100}, headers=auth_headers
    )

    assert refused.status_code == 409, refused.text


async def test_reopening_is_its_own_audited_action(
    client: AsyncClient, auth_headers: dict, test_user, db_session: Session
):
    lead = _lead(db_session, test_user.tenant_id, test_user.id)
    deal = await _deal(client, auth_headers, lead.id)
    await _close(client, auth_headers, deal["id"])

    reopened = await client.post(
        f"/v1/api/deals/{deal['id']}/reopen", json={"stage": "negotiation"}, headers=auth_headers
    )
    assert reopened.status_code == 200, reopened.text
    assert reopened.json()["stage"] == "negotiation"

    db_session.expire_all()
    rows = (
        db_session.query(AuditLog)
        .filter(AuditLog.entity == "Deal", AuditLog.entity_id == deal["id"])
        .order_by(AuditLog.id)
        .all()
    )
    actions = [row.action for row in rows]
    assert "create" in actions, actions
    assert "reopen" in actions, actions
    reopen_row = next(row for row in rows if row.action == "reopen")
    assert reopen_row.changes["stage"] == {"old": "won", "new": "negotiation"}

    # And it is open again, so it can be edited.
    edited = await client.patch(
        f"/v1/api/deals/{deal['id']}", json={"value_cents": 20000}, headers=auth_headers
    )
    assert edited.status_code == 200, edited.text
    assert edited.json()["value_cents"] == 20000


async def test_reopening_an_open_deal_is_refused(
    client: AsyncClient, auth_headers: dict, test_user, db_session: Session
):
    lead = _lead(db_session, test_user.tenant_id, test_user.id)
    deal = await _deal(client, auth_headers, lead.id, value_cents=1000)

    refused = await client.post(
        f"/v1/api/deals/{deal['id']}/reopen", json={"stage": "negotiation"}, headers=auth_headers
    )

    assert refused.status_code == 409, refused.text
    assert "already open" in refused.json()["error"]["message"]


async def test_a_conversion_writes_the_lead_and_the_deal(
    client: AsyncClient, auth_headers: dict, test_user, db_session: Session
):
    lead = _lead(db_session, test_user.tenant_id, test_user.id)

    converted = await client.post(
        f"/v1/api/leads/{lead.id}/convert?value_cents=50000", headers=auth_headers
    )
    assert converted.status_code == 200, converted.text
    deal_id = converted.json()["id"]

    db_session.expire_all()
    lead_rows = (
        db_session.query(AuditLog)
        .filter(AuditLog.entity == "Lead", AuditLog.entity_id == lead.id, AuditLog.action == "convert")
        .all()
    )
    deal_rows = (
        db_session.query(AuditLog)
        .filter(AuditLog.entity == "Deal", AuditLog.entity_id == deal_id)
        .all()
    )

    assert lead_rows, "the conversion is no longer recorded on the lead"
    assert deal_rows, "the deal the conversion produced has no audit row of its own"
    assert deal_rows[0].action == "create"
    assert deal_rows[0].changes["lead_id"]["new"] == lead.id
    assert deal_rows[0].changes["value_cents"]["new"] == 50000


async def test_the_policy_hides_another_workspaces_closed_deal_and_its_trail(
    workspace, client: AsyncClient, auth_headers: dict
):
    """The policy, not the route's own scoping.

    The tests above prove a closed deal cannot be changed through the API. This
    asks the database: an ordinary app-role session with a tenant set sees the
    deal it closed and the audit rows that record it, and neither another
    workspace's closed deal nor its trail.
    """
    from sqlalchemy import text

    from tests.conftest import app_role_sessionmaker

    _, owner_session, mine, my_user = workspace
    other_tenant, other_user = _seeded_workspace(owner_session)

    my_lead = _lead(owner_session, mine.id, my_user.id)
    my_deal = await _deal(client, auth_headers, my_lead.id)
    await _close(client, auth_headers, my_deal["id"])

    their_lead = _lead(owner_session, other_tenant.id, other_user.id)
    # their deal is written directly: the API would only ever serve it to them
    from app.models.crm import Deal

    their_deal = Deal(
        tenant_id=other_tenant.id,
        lead_id=their_lead.id,
        value_cents=777,
        stage_id=stage_id_for(owner_session, other_tenant.id, "won"),
    )
    owner_session.add(their_deal)
    owner_session.commit()
    owner_session.refresh(their_deal)
    their_audit = AuditLog(
        tenant_id=other_tenant.id,
        actor_id=other_user.id,
        actor_email=other_user.email,
        entity="Deal",
        entity_id=their_deal.id,
        action="create",
        changes={},
    )
    owner_session.add(their_audit)
    owner_session.commit()
    owner_session.refresh(their_audit)

    engine, Session = app_role_sessionmaker()
    try:
        with Session() as db:
            db.execute(
                text("SELECT set_config('app.current_tenant', :tenant, true)"),
                {"tenant": str(mine.id)},
            )
            seen = db.execute(
                text("SELECT count(*) FROM deals WHERE id = :id"), {"id": my_deal["id"]}
            ).scalar()
            trail = db.execute(
                text(
                    "SELECT count(*) FROM audit_logs "
                    "WHERE entity = 'Deal' AND entity_id = :id"
                ),
                {"id": my_deal["id"]},
            ).scalar()
            hidden = db.execute(
                text("SELECT count(*) FROM deals WHERE id = :id"), {"id": their_deal.id}
            ).scalar()
            hidden_trail = db.execute(
                text("SELECT count(*) FROM audit_logs WHERE id = :id"), {"id": their_audit.id}
            ).scalar()
    finally:
        engine.dispose()

    assert seen == 1, "the app role cannot see the deal it closed"
    assert trail >= 1, "the app role cannot see the audit trail of the deal it closed"
    assert hidden == 0, (
        "the app role read another workspace's closed deal with its own tenant set: "
        f"{hidden}. Row level security is not enforcing the policy."
    )
    assert hidden_trail == 0, (
        "the app role read another workspace's audit row with its own tenant set: "
        f"{hidden_trail}. Row level security is not enforcing the policy."
    )


async def test_reopening_without_a_stage_goes_back_where_it_was(
    client: AsyncClient, auth_headers, db_session, test_user
):
    """
    The close records where the deal came from; reopening reads it back.

    Defaulting to a fixed stage would move a deal somebody closed by mistake out
    of the column it belonged in, which is the kind of quiet help that costs
    more than it saves.
    """
    lead = _lead(db_session, test_user.tenant_id, test_user.id)
    db_session.add(lead)
    db_session.commit()
    db_session.refresh(lead)

    deal = await client.post(
        "/v1/api/deals/",
        json={"lead_id": lead.id, "value_cents": 500000, "stage": "proposal"},
        headers=auth_headers,
    )
    assert deal.status_code in (200, 201), deal.text
    deal_id = deal.json()["id"]

    closed = await client.post(
        f"/v1/api/deals/{deal_id}/close", json={"outcome": "won"}, headers=auth_headers
    )
    assert closed.status_code == 200, closed.text

    reopened = await client.post(f"/v1/api/deals/{deal_id}/reopen", json={}, headers=auth_headers)
    assert reopened.status_code == 200, reopened.text
    assert reopened.json()["stage"] == "proposal", reopened.text


async def test_reopening_a_deal_whose_trail_names_a_stage_we_no_longer_have(
    client: AsyncClient, auth_headers, db_session, test_user
):
    """
    A stage from before a rename must not become a 500.

    The trail is a record of what happened, and what happened can name a stage
    this workspace no longer has. Handing that word to the UPDATE fails on the
    foreign key, so the reopen falls back to the first open column on this
    workspace's board - "new", the stage a new deal starts in. It used to fall
    back to the word "negotiation", which was the product's own vocabulary
    pretending to be the business's; a workspace that renamed every stage would
    have been sent to a column it does not have.
    """
    from app.models.audit import AuditLog
    from datetime import datetime, timezone

    lead = _lead(db_session, test_user.tenant_id, test_user.id)
    db_session.add(lead)
    db_session.commit()
    db_session.refresh(lead)

    deal = await client.post(
        "/v1/api/deals/",
        json={"lead_id": lead.id, "value_cents": 500000, "stage": "proposal"},
        headers=auth_headers,
    )
    assert deal.status_code in (200, 201), deal.text
    deal_id = deal.json()["id"]

    closed = await client.post(
        f"/v1/api/deals/{deal_id}/close",
        json={"outcome": "lost", "lost_reason": "Chose a competitor"},
        headers=auth_headers,
    )
    assert closed.status_code == 200, closed.text

    # A close row that names a stage nobody can hold any more.
    db_session.add(
        AuditLog(
            tenant_id=test_user.tenant_id,
            entity="Deal",
            entity_id=deal_id,
            action="close",
            changes={"stage": {"old": "contacted", "new": "lost"}},
            created_at=datetime.now(timezone.utc),
        )
    )
    db_session.commit()

    reopened = await client.post(f"/v1/api/deals/{deal_id}/reopen", json={}, headers=auth_headers)
    assert reopened.status_code == 200, reopened.text
    assert reopened.json()["stage"] == "new", reopened.text
