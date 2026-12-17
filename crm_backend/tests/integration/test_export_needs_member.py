# tests/integration/test_export_needs_member.py
"""
A read-only role does not get to download the customer list.

A viewer can see records and change none of them. Handing them a CSV of every
contact defeats the role in one request, and the same is true of leads, deals and
invoices, so all four exports are checked rather than only the one that was
noticed.

The API answers as the product's role, so the exports run under row level
security rather than around it. Seeding stays on the owner connection: creating a
workspace and its first rows is cross-tenant work by nature. The control is the
member's own export: it must succeed and must contain this workspace's contact,
which is what makes the other workspace's contact being absent mean something.
"""

import uuid

import pytest
from sqlalchemy import text

from app.authentication.hashing import hash_password
from app.core.roles import ROLE_ADMIN, ROLE_MEMBER, ROLE_VIEWER, seed_workspace_roles
from app.models.auth import User

pytestmark = pytest.mark.asyncio

EXPORTS = (
    "/v1/api/contacts/export",
    "/v1/api/leads/export",
    "/v1/api/deals/export",
    "/v1/api/finance/invoices/export",
)


def _workspace_user(owner_session, role: str, tenant_id: int | None = None) -> User:
    """A committed user in a workspace, on the connection that may create one."""
    from app.models.tenant import Tenant

    if tenant_id is None:
        tenant = Tenant(name=f"Export {uuid.uuid4().hex[:6]}", currency="INR")
        owner_session.add(tenant)
        owner_session.commit()
        owner_session.refresh(tenant)
        tenant_id = tenant.id

    roles = seed_workspace_roles(owner_session, tenant_id)
    user = User(
        email=f"export_{uuid.uuid4().hex[:8]}@example.com",
        hashed_password=hash_password("SecurePass123!"),
        name=f"Export {role}",
        tenant_id=tenant_id,
        role_id=roles[role].id,
    )
    owner_session.add(user)
    owner_session.commit()
    owner_session.refresh(user)
    return user


def _contact(owner_session, tenant_id: int, owner_id: int, name: str) -> str:
    email = f"buyer-{uuid.uuid4().hex[:8]}@example.com"
    owner_session.execute(
        text(
            "INSERT INTO contacts (tenant_id, name, email, owner_id) "
            "VALUES (:tenant, :name, :email, :owner)"
        ),
        {"tenant": tenant_id, "name": name, "email": email, "owner": owner_id},
    )
    owner_session.commit()
    return email


@pytest.mark.parametrize("path", EXPORTS)
async def test_a_viewer_cannot_export(app_role_client, headers_for, path):
    client, owner_session = app_role_client
    viewer = _workspace_user(owner_session, ROLE_VIEWER)

    refused = await client.get(path, headers=headers_for(viewer))

    assert refused.status_code == 403, f"{path} answered {refused.status_code}"


@pytest.mark.parametrize("path", EXPORTS)
async def test_a_member_can_still_export(app_role_client, headers_for, path):
    client, owner_session = app_role_client
    member = _workspace_user(owner_session, ROLE_MEMBER)

    allowed = await client.get(path, headers=headers_for(member))

    assert allowed.status_code == 200, f"{path} answered {allowed.status_code}"


async def test_the_export_holds_only_this_workspaces_rows(app_role_client, headers_for):
    """The control, and the reason this file runs as the product's role.

    A member's export must contain their own contact - otherwise an empty
    database would pass - and must not contain another workspace's contact.

    This is the export path being scoped, not the policy being enforced: pointed
    at the owner connection with row level security bypassed, this test still
    passes, because the export query filters by tenant too. The policy is checked
    by the next test, which asks the database for the row directly.
    """
    client, owner_session = app_role_client
    member = _workspace_user(owner_session, ROLE_MEMBER)
    other = _workspace_user(owner_session, ROLE_ADMIN)

    mine = _contact(owner_session, member.tenant_id, member.id, "My Buyer")
    theirs = _contact(owner_session, other.tenant_id, other.id, "Their Buyer")

    exported = await client.get("/v1/api/contacts/export", headers=headers_for(member))
    assert exported.status_code == 200, exported.text
    body = exported.text

    assert mine in body, (
        "the member's own contact is missing from their export, so the check "
        "below proves nothing about isolation"
    )
    assert theirs not in body, (
        "another workspace's contact was exported: the export path is not "
        "confined to the caller's workspace"
    )


async def test_the_policy_is_on_while_the_export_is_served(app_role_client):
    """The policy itself, on the same connection, with no query of ours in the way.

    Without this the file would be claiming row level security coverage it does
    not have: the export assertions above pass with the policy switched off.
    """
    from tests.conftest import app_role_sessionmaker

    _, owner_session = app_role_client
    member = _workspace_user(owner_session, ROLE_MEMBER)
    other = _workspace_user(owner_session, ROLE_ADMIN)
    _contact(owner_session, member.tenant_id, member.id, "My Buyer")
    _contact(owner_session, other.tenant_id, other.id, "Their Buyer")

    engine, Session = app_role_sessionmaker()
    try:
        with Session() as db:
            db.execute(
                text("SELECT set_config('app.current_tenant', :tenant, true)"),
                {"tenant": str(member.tenant_id)},
            )
            mine = db.execute(
                text("SELECT count(*) FROM contacts WHERE tenant_id = :t"),
                {"t": member.tenant_id},
            ).scalar()
            theirs = db.execute(
                text("SELECT count(*) FROM contacts WHERE tenant_id = :t"),
                {"t": other.tenant_id},
            ).scalar()
    finally:
        engine.dispose()

    assert mine >= 1, "the app role cannot see its own workspace's contacts"
    assert theirs == 0, (
        "the app role read another workspace's contacts with its own tenant set: "
        f"{theirs}. Row level security is not enforcing the policy."
    )
