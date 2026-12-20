# tests/integration/test_a_lead_always_has_a_status.py
"""
A lead always has a status, whichever door it came in by.

There are three ways a lead gets created - somebody types one in, a CSV is
imported, a stranger fills in the form on a shop's website - and the list
endpoint types status as an enum. So a single row with no status makes the whole
Leads screen answer a response-validation error, not just that row: the
workspace sees no leads at all.

All three paths named "new" before this test existed. What did not exist was a
database default, so anything else that inserts a lead - a seeder, a script, a
fourth path written next month - could write NULL and take the screen down. The
test walks the three doors and then inserts one row without a status at all, to
prove the database itself refuses to leave it empty.
"""

import uuid

import pytest
from httpx import AsyncClient
from sqlalchemy import text

pytestmark = pytest.mark.asyncio


def _phone() -> str:
    return "+9190000" + uuid.uuid4().hex[:5].translate(str.maketrans("abcdef", "123456"))


async def test_a_lead_typed_in_by_hand_has_a_status(
    client: AsyncClient, db_session, make_workspace_user, headers_for
):
    user = make_workspace_user()
    made = await client.post(
        "/v1/api/leads/",
        json={"name": "Hand written", "phone": _phone()},
        headers=headers_for(user),
    )
    assert made.status_code in (200, 201), made.text
    assert made.json()["status"] == "new"


async def test_an_imported_lead_has_a_status(
    client: AsyncClient, db_session, make_workspace_user, headers_for
):
    user = make_workspace_user()
    made = await client.post(
        "/v1/api/leads/bulk-import",
        json={
            "leads": [{"name": "Imported row", "phone": _phone()}],
            # The import route asks where the list came from, because a lead
            # without a provenance basis is the state this product refuses.
            "consent_basis": "customer_provided",
        },
        headers=headers_for(user),
    )
    assert made.status_code in (200, 201), made.text

    listed = await client.get("/v1/api/leads/?q=Imported row", headers=headers_for(user))
    assert listed.status_code == 200, listed.text
    rows = [row for row in listed.json() if row["name"] == "Imported row"]
    assert rows and rows[0]["status"] == "new"


async def test_a_lead_from_the_website_form_has_a_status(
    client: AsyncClient, db_session, make_workspace_user, headers_for
):
    from app.services import lead_capture

    user = make_workspace_user()
    form = lead_capture.ensure_form(db_session, user.tenant_id, user.id)
    lead_capture.set_enabled(db_session, user.tenant_id, True)

    posted = await client.post(
        f"/v1/api/capture/{form.token}",
        json={"name": "From the form", "phone": _phone()},
    )
    assert posted.status_code == 200, posted.text

    db_session.expire_all()
    listed = await client.get("/v1/api/leads/?q=From the form", headers=headers_for(user))
    assert listed.status_code == 200, listed.text
    rows = [row for row in listed.json() if row["name"] == "From the form"]
    assert rows and rows[0]["status"] == "new"


async def test_the_database_itself_will_not_leave_a_status_empty(
    client: AsyncClient, db_session, make_workspace_user
):
    """
    The three paths above already name it. This is the one that keeps a fourth
    path from taking the screen down: insert a lead without mentioning status
    and the database fills it in.
    """
    user = make_workspace_user()
    db_session.execute(
        text(
            "INSERT INTO leads (tenant_id, owner_id, name, created_at) "
            "VALUES (:tenant_id, :owner_id, 'No status named', now())"
        ),
        {"tenant_id": user.tenant_id, "owner_id": user.id},
    )
    db_session.commit()

    stored = db_session.execute(
        text("SELECT status FROM leads WHERE name = 'No status named' AND tenant_id = :t"),
        {"t": user.tenant_id},
    ).scalar_one()
    assert stored == "new", "the database let a lead be written without a status"
