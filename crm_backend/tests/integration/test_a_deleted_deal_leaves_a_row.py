# tests/integration/test_a_deleted_deal_leaves_a_row.py
"""
Deleting a deal says so, and the lead's trail still reads.

Two things were wrong. Deleting a deal wrote no row at all, so the lead's convert
row pointed at an id that no longer existed and nothing said why. And the delete
was never committed: the repo flushes, the service is the caller that commits,
and this path had no commit - so a deleted deal came back on the next request.

Both are measured here through a second connection, because a test that shares
the transaction cannot tell a committed delete from a flushed one.
"""
# The API answers as the product's role here: committing_client is shadowed below
# with the app-role client, whose requests commit on the app's own connection, so
# the delete that this file is about is a delete the policy allowed. Seeding stays
# on the owner connection, and the reads back go through a second connection,
# because a test that shares a transaction with the code under test cannot tell a
# committed row from a flushed one. The last test asks the database directly.


import pytest
import pytest_asyncio
from tests.stages import stage_id_for

pytestmark = pytest.mark.asyncio

CONFIRM = {"X-Confirm-Password": "SecurePass123!"}


@pytest_asyncio.fixture
async def committing_client(app_role_client, mock_celery_tasks):
    """The app role, committing per request.

    app_role_client already gives every request its own session on the product's
    connection, which commits - so it is the committing client this file needs,
    with the policy on. (client, owner_session): the owner session seeds.
    """
    return app_role_client


async def _converted_lead(committing_client):
    client, session = committing_client
    from tests.integration.test_an_audit_row_survives_its_request import (
        _headers,
        _workspace_and_admin,
    )

    user = _workspace_and_admin(session, 9701)
    headers = await _headers(client, user)
    lead = await client.post("/v1/api/leads/", json={"name": "Delete Me"}, headers=headers)
    assert lead.status_code in (200, 201), lead.text
    deal = await client.post(
        f"/v1/api/leads/{lead.json()['id']}/convert", params={"value_cents": 1234}, headers=headers
    )
    assert deal.status_code == 200, deal.text
    return client, headers, lead.json()["id"], deal.json()["id"], user


async def test_the_delete_is_committed_and_written_down(committing_client, fresh_session):
    client, headers, lead_id, deal_id, user = await _converted_lead(committing_client)

    deleted = await client.delete(
        f"/v1/api/deals/{deal_id}", headers={**headers, **CONFIRM}
    )
    assert deleted.status_code == 204, deleted.text

    reader = fresh_session()
    from sqlalchemy import text

    still_there = reader.execute(
        text("select count(*) from deals where id = :id"), {"id": deal_id}
    ).scalar_one()
    assert still_there == 0, "the delete was flushed and not committed: the deal came back"

    row = reader.execute(
        text(
            "select action, changes from audit_logs where entity = 'Deal' "
            "and entity_id = :id and action = 'delete'"
        ),
        {"id": deal_id},
    ).mappings().first()
    assert row is not None, "deleting a deal left no row in the trail"
    assert row["changes"]["deleted"]["lead_id"] == lead_id, row["changes"]
    assert row["changes"]["deleted"]["converted_from_lead"] is True, row["changes"]


async def test_the_leads_trail_says_the_conversion_deal_is_gone(committing_client):
    client, headers, lead_id, deal_id, user = await _converted_lead(committing_client)

    deleted = await client.delete(f"/v1/api/deals/{deal_id}", headers={**headers, **CONFIRM})
    assert deleted.status_code == 204, deleted.text

    timeline = await client.get(f"/v1/api/leads/{lead_id}/timeline", headers=headers)
    assert timeline.status_code == 200, timeline.text
    rows = timeline.json()

    actions = [(row["entity"], row["action"]) for row in rows]
    assert ("Deal", "create") in actions, actions
    assert ("Deal", "delete") in actions, f"the trail does not say the deal was deleted: {actions}"
    assert ("Lead", "convert") in actions, actions


async def _deleted_deal(committing_client):
    """A converted lead whose deal was then deleted, as the product's role."""
    client, session = committing_client
    from tests.integration.test_an_audit_row_survives_its_request import (
        _headers,
        _workspace_and_admin,
    )

    user = _workspace_and_admin(session, 9701)
    headers = await _headers(client, user)
    lead = await client.post("/v1/api/leads/", json={"name": "Delete Me"}, headers=headers)
    assert lead.status_code in (200, 201), lead.text
    deal = await client.post(
        f"/v1/api/leads/{lead.json()['id']}/convert",
        params={"value_cents": 4321},
        headers=headers,
    )
    assert deal.status_code == 200, deal.text
    deleted = await client.delete(
        f"/v1/api/deals/{deal.json()['id']}", headers={**headers, **CONFIRM}
    )
    assert deleted.status_code == 204, deleted.text
    return client, session, headers, lead.json()["id"], deal.json()["id"], user


async def test_the_policy_hides_another_workspaces_deleted_deal(committing_client):
    """The policy, not the delete route's own scoping.

    The tests above prove a delete is committed and written down. This asks the
    database: an ordinary app-role session with a tenant set sees the audit row of
    the deal it deleted, and neither another workspace's audit row nor its deal.
    """
    from sqlalchemy import text

    from app.models.audit import AuditLog
    from app.models.crm import Deal, Lead
    from tests.conftest import app_role_sessionmaker

    _, owner_session, _, lead_id, deal_id, user = await _deleted_deal(committing_client)

    from tests.integration.test_an_audit_row_survives_its_request import _workspace_and_admin

    other = _workspace_and_admin(owner_session, 9702)
    their_lead = Lead(tenant_id=other.tenant_id, name="Their lead", owner_id=other.id)
    owner_session.add(their_lead)
    owner_session.commit()
    owner_session.refresh(their_lead)
    their_deal = Deal(
        tenant_id=other.tenant_id,
        lead_id=their_lead.id,
        value_cents=500,
        stage_id=stage_id_for(owner_session, other.tenant_id, "new"),
    )
    owner_session.add(their_deal)
    owner_session.commit()
    owner_session.refresh(their_deal)
    their_row = AuditLog(
        tenant_id=other.tenant_id,
        actor_id=other.id,
        actor_email=other.email,
        entity="Deal",
        entity_id=their_deal.id,
        action="delete",
        changes={"deleted": {"lead_id": their_lead.id}},
    )
    owner_session.add(their_row)
    owner_session.commit()
    owner_session.refresh(their_row)

    engine, Session = app_role_sessionmaker()
    try:
        with Session() as db:
            db.execute(
                text("SELECT set_config('app.current_tenant', :tenant, true)"),
                {"tenant": str(user.tenant_id)},
            )
            mine = db.execute(
                text(
                    "SELECT count(*) FROM audit_logs WHERE entity = 'Deal' "
                    "AND entity_id = :id AND action = 'delete'"
                ),
                {"id": deal_id},
            ).scalar()
            hidden = db.execute(
                text("SELECT count(*) FROM audit_logs WHERE id = :id"), {"id": their_row.id}
            ).scalar()
            hidden_deal = db.execute(
                text("SELECT count(*) FROM deals WHERE id = :id"), {"id": their_deal.id}
            ).scalar()
    finally:
        engine.dispose()

    assert mine == 1, "the app role cannot see the audit row of the deal it deleted"
    assert hidden == 0, (
        "the app role read another workspace's audit row with its own tenant set: "
        f"{hidden}. Row level security is not enforcing the policy."
    )
    assert hidden_deal == 0, (
        "the app role read another workspace's deal with its own tenant set: "
        f"{hidden_deal}. Row level security is not enforcing the policy."
    )
