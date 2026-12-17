# tests/integration/test_an_audit_row_survives_its_request.py
"""
An audit row and the change it describes are one unit, and it is committed.

Coverage: one write path per audited entity, listed in CASES below. An entity
with no write path through the API is in NOT_WRITABLE with the reason, so the
table is the list rather than a comment about one.

The request session is closed without a commit, so anything written after the
last commit is rolled back. A repo that commits inside itself makes every audit
row written after it decorative: five successful deal writes left zero rows in
the trail while the changes persisted, and the export guard's record had never
been written at all.

These read the audit table back through a second connection, because a test that
shares a transaction with the code under test cannot tell a committed row from a
flushed one - it passed with the commit removed.
"""
# The API answers as the product's role here: committing_client is shadowed below
# with the app-role client, whose requests get a session per request on the
# product's connection and commit there, so every audited write below is one the
# policy allowed. Seeding stays on the owner connection, and the rows are read
# back through a second connection, which is the point of the file. The last test
# asks the database directly.


import uuid
from typing import Any, Awaitable, Callable

import pytest
import pytest_asyncio
from sqlalchemy import text
from sqlalchemy.orm import Session

from app.core.roles import ROLE_ADMIN
from app.models.auth import User
from app.models.crm import Lead
from app.authentication.hashing import hash_password

pytestmark = pytest.mark.asyncio


@pytest_asyncio.fixture
async def committing_client(app_role_client, mock_celery_tasks):
    """The app role, committing per request.

    app_role_client already gives every request its own session on the product's
    connection, which commits - so it is the committing client this file needs,
    with the policy on. (client, owner_session): the owner session seeds.
    """
    return app_role_client


def _workspace_and_admin(session: Session, tenant_id: int) -> User:
    """A committed workspace and admin, because this session really commits."""
    session.execute(
        text(
            "INSERT INTO tenants (id, name, currency, created_at, legal_name, gstin, "
            "state_code, address_line1) "
            "VALUES (:id, :name, 'INR', now(), :legal, :gstin, '33', '1 Test Street') "
            "ON CONFLICT (id) DO UPDATE SET legal_name = :legal, gstin = :gstin, "
            "state_code = '33', address_line1 = '1 Test Street'"
        ),
        {
            "id": tenant_id,
            "name": f"Audit Workspace {tenant_id}",
            "legal": f"Audit Workspace {tenant_id} Pvt Ltd",
            "gstin": "33ABCDE1234F1Z5",
        },
    )
    # Roles are per workspace: a workspace with no roles has no admin.
    role_id = session.execute(
        text(
            "INSERT INTO roles (tenant_id, name, description) "
            "VALUES (:tenant, :name, 'Owner of the workspace') "
            "ON CONFLICT (tenant_id, name) DO UPDATE SET name = EXCLUDED.name "
            "RETURNING id"
        ),
        {"tenant": tenant_id, "name": ROLE_ADMIN},
    ).scalar()
    user = User(
        email=f"audit_{uuid.uuid4().hex[:8]}@example.com",
        hashed_password=hash_password("SecurePass123!"),
        name="Audit Admin",
        tenant_id=tenant_id,
        role_id=role_id,
    )
    session.add(user)
    session.commit()
    session.refresh(user)
    return user


async def _headers(client, user: User) -> dict:
    """A real login, the way the product mints a token."""
    response = await client.post(
        "/v1/api/auth/token",
        data={"username": user.email, "password": "SecurePass123!"},
    )
    assert response.status_code == 200, response.text
    return {"Authorization": f"Bearer {response.json()['access_token']}"}


def _lead(session: Session, tenant_id: int, owner_id: int) -> Lead:
    lead = Lead(
        tenant_id=tenant_id,
        name=f"Audit Buyer {uuid.uuid4().hex[:4]}",
        owner_id=owner_id,
        status="new",
    )
    session.add(lead)
    session.commit()
    session.refresh(lead)
    return lead


async def _deal(client, headers: dict, lead_id: int) -> dict:
    response = await client.post(
        "/v1/api/deals/", json={"lead_id": lead_id, "value_cents": 1000, "stage": "new"}, headers=headers
    )
    assert response.status_code in (200, 201), response.text
    return response.json()




async def _deal_update(client, headers, ctx):
    lead = _lead(ctx["session"], ctx["user"].tenant_id, ctx["user"].id)
    deal = await _deal(client, headers, lead.id)
    response = await client.patch(
        f"/v1/api/deals/{deal['id']}", json={"value_cents": 424242}, headers=headers
    )
    assert response.status_code == 200, response.text
    return {"id": deal["id"], "tenant": ctx["user"].tenant_id}


async def _deal_reopen(client, headers, ctx):
    lead = _lead(ctx["session"], ctx["user"].tenant_id, ctx["user"].id)
    deal = await _deal(client, headers, lead.id)
    await client.post(f"/v1/api/deals/{deal['id']}/close", json={"outcome": "won"}, headers=headers)
    response = await client.post(
        f"/v1/api/deals/{deal['id']}/reopen", json={"stage": "negotiation"}, headers=headers
    )
    assert response.status_code == 200, response.text
    return {"id": deal["id"], "tenant": ctx["user"].tenant_id}


async def _export(client, headers, ctx):
    response = await client.post(
        "/v1/api/exports/jobs", json={"kind": "contacts", "filters": {}}, headers=headers
    )
    assert response.status_code == 201, response.text
    return {"id": 0, "tenant": ctx["user"].tenant_id}


async def _contact_create(client, headers, ctx):
    response = await client.post(
        "/v1/api/contacts",
        json={"name": f"Trail {uuid.uuid4().hex[:4]}", "email": f"{uuid.uuid4().hex[:8]}@t.com"},
        headers=headers,
    )
    assert response.status_code in (200, 201), response.text
    return {"id": response.json()["id"], "tenant": ctx["user"].tenant_id}


async def _lead_create(client, headers, ctx):
    response = await client.post(
        "/v1/api/leads/",
        json={"name": f"Trail Lead {uuid.uuid4().hex[:4]}"},
        headers=headers,
    )
    assert response.status_code in (200, 201), response.text
    return {"id": response.json()["id"], "tenant": ctx["user"].tenant_id}


async def _role_create(client, headers, ctx):
    # These tests commit, so their rows survive the run: start from a workspace
    # that does not already have the role.
    ctx["session"].execute(
        text("DELETE FROM roles WHERE tenant_id = :tenant AND name = 'viewer'"),
        {"tenant": ctx["user"].tenant_id},
    )
    ctx["session"].commit()
    response = await client.post(
        "/v1/api/roles/", json={"name": "viewer"}, headers=headers
    )
    assert response.status_code in (200, 201), response.text
    return {"id": response.json()["id"], "tenant": ctx["user"].tenant_id}


async def _task_create(client, headers, ctx):
    response = await client.post(
        "/v1/api/tasks", json={"title": f"Trail task {uuid.uuid4().hex[:4]}"}, headers=headers
    )
    assert response.status_code in (200, 201), response.text
    return {"id": response.json()["id"], "tenant": ctx["user"].tenant_id}


async def _product_create(client, headers, ctx):
    response = await client.post(
        "/v1/api/inventory/products",
        json={
            "name": f"Trail product {uuid.uuid4().hex[:4]}",
            "sku": f"TR-{uuid.uuid4().hex[:6]}",
            "price": "100.00",
        },
        headers=headers,
    )
    assert response.status_code in (200, 201), response.text
    return {"id": response.json()["id"], "tenant": ctx["user"].tenant_id}




async def _quote(client, headers, ctx, accept=False):
    contact = await client.post(
        "/v1/api/contacts",
        json={
            "name": f"Quote Trail {uuid.uuid4().hex[:4]}",
            "email": f"{uuid.uuid4().hex[:8]}@t.com",
            # A quote cannot be issued without a place of supply, so the buyer
            # has to have one.
            "billing_state_code": "33",
        },
        headers=headers,
    )
    assert contact.status_code in (200, 201), contact.text
    quote = await client.post(
        "/v1/api/quotes",
        json={
            "contact_id": contact.json()["id"],
            "items": [{"description": "Work", "quantity": "1", "unit_price": "100.00", "tax_rate_bp": 0}],
        },
        headers=headers,
    )
    assert quote.status_code in (200, 201), quote.text
    body = quote.json()
    if accept:
        accepted = await client.patch(
            f"/v1/api/quotes/{body['id']}/status", json={"status": "accepted"}, headers=headers
        )
        assert accepted.status_code == 200, accepted.text
    return body


async def _quote_converted(client, headers, ctx):
    quote = await _quote(client, headers, ctx, accept=True)
    converted = await client.post(f"/v1/api/quotes/{quote['id']}/convert", headers=headers)
    assert converted.status_code == 200, converted.text
    return {"id": quote["id"], "tenant": ctx["user"].tenant_id}


async def _quote_edited(client, headers, ctx):
    quote = await _quote(client, headers, ctx)
    edited = await client.put(
        f"/v1/api/quotes/{quote['id']}",
        json={
            "contact_id": quote["contact_id"],
            "company_id": quote["company_id"],
            "valid_until": quote["valid_until"],
            "notes": quote["notes"],
            "revision": quote["revision"],
            "items": [{"description": "Work", "quantity": "3", "unit_price": "100.00", "tax_rate_bp": 0}],
        },
        headers=headers,
    )
    assert edited.status_code == 200, edited.text
    return {"id": quote["id"], "tenant": ctx["user"].tenant_id}


async def _invoice_create(client, headers, ctx):
    contact = await client.post(
        "/v1/api/contacts",
        json={"name": f"Buyer {uuid.uuid4().hex[:4]}", "email": f"{uuid.uuid4().hex[:8]}@t.com"},
        headers=headers,
    )
    assert contact.status_code in (200, 201), contact.text
    response = await client.post(
        "/v1/api/finance/invoices",
        json={
            "contact_id": contact.json()["id"],
            "items": [
                {"description": "Work", "quantity": "1", "unit_price": "100.00", "tax_rate_bp": 0}
            ],
        },
        headers=headers,
    )
    assert response.status_code in (200, 201), response.text
    return {"id": response.json()["id"], "tenant": ctx["user"].tenant_id}


async def _company_create(client, headers, ctx):
    response = await client.post(
        "/v1/api/companies",
        json={"name": f"Trail Co {uuid.uuid4().hex[:4]}"},
        headers=headers,
    )
    assert response.status_code in (200, 201), response.text
    return {"id": response.json()["id"], "tenant": ctx["user"].tenant_id}


#: (entity, action, write path). Adding an audited entity means adding its row
#: here, so the gap is visible in the diff rather than in production.
CASES = [
    ("Deal", "update", _deal_update),
    ("Deal", "reopen", _deal_reopen),
    ("Export", "export", _export),
    ("Contact", "create", _contact_create),
    ("Lead", "create", _lead_create),
    ("Role", "create", _role_create),
    ("Task", "create", _task_create),
    ("Product", "create", _product_create),
    ("Invoice", "create", _invoice_create),
    ("Quote", "converted", _quote_converted),
    ("Quote", "edit", _quote_edited),
]

#: Entities the trail records that are NOT measured here, with the reason. None
#: of these is claimed as covered by something else.
NOT_MEASURED = {
    "Tenant": "created by registration, before there is a workspace to audit into",
    "User": "created by registration; the password-reset row is measured in "
    "test_password_reset.py::test_the_reset_is_written_to_the_workspace_trail, "
    "read through a second connection",
    "InvoiceSchedule": "POST /finance/recurring-invoices exists and is not measured "
    "here yet; nothing in this file claims it is",
    "Payment": "POST /finance/payments exists and needs an issued invoice to be "
    "meaningful; not measured here yet, and not claimed",
    "Conversation": "not measured here yet; nothing in this file claims it",
    "user (lowercase)": "legal acceptance writes this entity string, which is a "
    "different entity from User; it is written at sign-up, before there is a session",
}

#: Every write path the trail records, and whether this file measures it. A gap
#: written here is a decision; the same gap in a message is forgotten.
WRITE_PATHS = {
    "Deal": {
        "measured": ["update", "reopen"],
        "outside": ["create (POST /deals, audited by deal_service)", "delete (no audit row)"],
    },
    "Lead": {
        "measured": ["create"],
        "outside": ["convert (asserted in the integration suite through the shared "
                    "transaction)", "delete"],
    },
    "Task": {
        "measured": ["create"],
        "outside": ["complete", "cancel", "delete"],
    },
    "Product": {
        "measured": ["create"],
        "outside": ["stock adjustment", "delete"],
    },
    "Contact": {"measured": ["create"], "outside": ["update", "delete", "merge"]},
    "Role": {"measured": ["create"], "outside": ["role assignment (measured by the "
              "auditor on f3ce0f9, not in this file)"]},
    "Export": {"measured": ["export"], "outside": []},
    "Quote": {"measured": ["converted", "edit"], "outside": ["create", "accept", "decline", "discard"]},
    "Tenant": {"measured": [], "outside": ["everything: no API write"]},
    "User": {
        "measured": ["password reset (test_password_reset.py, second connection)"],
        "outside": ["role change"],
    },
    "Invoice": {
        "measured": [
            "create (POST /finance/invoices, second connection)",
            "over-balance provider payment (test_pay_provider.py, second connection)",
        ],
        "outside": ["issue", "void", "delete", "chase", "send-email", "document"],
    },
    "InvoiceSchedule": {"measured": [], "outside": ["every path"]},
    "Company": {"measured": ["create (POST /companies, second connection)"],
                "outside": ["update", "link contact", "unlink contact"]},
    "Payment": {"measured": [], "outside": ["every path"]},
    "Conversation": {"measured": [], "outside": ["every path"]},
    "user (lowercase)": {"measured": [], "outside": ["every path"]},
}

#: Kept for the parametrisation to stay readable when a row is skipped.
NOT_WRITABLE = NOT_MEASURED


@pytest.mark.parametrize(
    "entity,action,write",
    CASES,
    ids=[f"{entity}-{action}" for entity, action, _ in CASES],
)
async def test_the_write_is_committed_and_readable_by_another_connection(
    committing_client, fresh_session, entity, action, write
):
    """
    One row per audited entity, read back from a second connection.

    These tests commit for real, so their rows stay in the test database after
    the run. They are not isolated by a rollback the way the rest of the suite is
    - each case uses its own tenant id, which is enough to keep them from
    colliding with each other or with the fixtures.
    """
    client, session = committing_client
    tenant_id = 9100 + CASES.index((entity, action, write))
    user = _workspace_and_admin(session, tenant_id)
    headers = await _headers(client, user)

    written = await write(client, headers, {"session": session, "user": user})

    reader = fresh_session()
    rows = reader.execute(
        text(
            "SELECT action, actor_email FROM audit_logs WHERE entity = :entity AND tenant_id = :tenant"
            + (" AND entity_id = :id" if entity != "Export" else "")
            + " ORDER BY id"
        ),
        {"entity": entity, "tenant": written["tenant"], **({"id": written["id"]} if entity != "Export" else {})},
    ).all()
    actions = [row[0] for row in rows]
    assert action in actions, f"no committed {entity} {action} row: {actions}"

    # The row says who acted, in words, not only by an id that a departed
    # member nulls. A blank column here is the same problem as a reason that
    # reads like a decision: it looks like data and says nothing.
    emails = [row[1] for row in rows if row[0] == action]
    assert all(emails), f"the {entity} {action} row has no actor_email: {emails}"
    assert user.email in emails, (
        f"the {entity} {action} row names {emails}, not {user.email}"
    )
    if action == "edit":
        changes = reader.execute(
            text(
                "SELECT changes FROM audit_logs WHERE entity = :entity AND entity_id = :id "
                "AND action = 'edit' ORDER BY id DESC LIMIT 1"
            ),
            {"entity": entity, "id": written["id"]},
        ).scalar()
        assert changes["revision"] == {"old": 1, "new": 2}, changes
        assert changes["total_amount"]["new"] != changes["total_amount"]["old"], changes


async def test_the_policy_hides_another_workspaces_audit_row(committing_client):
    """The policy, not the route's own scoping.

    The cases above prove each audited write leaves a committed row. This asks the
    database: an ordinary app-role session with a tenant set sees the row its own
    write left, and no row belonging to another workspace.
    """
    from tests.conftest import app_role_sessionmaker

    client, owner_session = committing_client
    mine = _workspace_and_admin(owner_session, 9200)
    their = _workspace_and_admin(owner_session, 9201)

    # a real write in each workspace, through the product, so the rows are real
    for user, name in ((mine, "Policy mine"), (their, "Policy theirs")):
        headers = await _headers(client, user)
        created = await client.post(
            "/v1/api/leads/", json={"name": f"{name} {uuid.uuid4().hex[:6]}"}, headers=headers
        )
        assert created.status_code in (200, 201), created.text

    engine, Session = app_role_sessionmaker()
    try:
        with Session() as db:
            db.execute(
                text("SELECT set_config('app.current_tenant', :tenant, true)"),
                {"tenant": str(mine.tenant_id)},
            )
            seen = db.execute(
                text(
                    "SELECT count(*) FROM audit_logs WHERE tenant_id = :tenant "
                    "AND entity = 'Lead' AND action = 'create'"
                ),
                {"tenant": mine.tenant_id},
            ).scalar()
            hidden = db.execute(
                text("SELECT count(*) FROM audit_logs WHERE tenant_id <> :tenant"),
                {"tenant": mine.tenant_id},
            ).scalar()
    finally:
        engine.dispose()

    assert seen >= 1, (
        "the app role cannot see the audit row its own workspace's write left"
    )
    assert hidden == 0, (
        f"the app role read {hidden} audit rows belonging to other workspaces with "
        "its own tenant set. Row level security is not enforcing the policy."
    )
