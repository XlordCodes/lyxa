# tests/integration/test_phase1_hardening.py
"""
Phase 1 hardening tests.

One test per fix in the phase 1 security baseline:

1. Tenant credential routes refuse another workspace
2. Delivery KPIs are scoped to the caller's tenant
3. Sentiment mix is scoped to the caller's tenant
4. WhatsApp verification echoes the challenge verbatim
5. Role endpoints receive a User from require_admin(), not a bool
6. The database seeder refuses to run without SEED_ADMIN_PASSWORD
"""

import uuid
from datetime import timedelta

import pytest
from httpx import AsyncClient

from app.authentication.hashing import hash_password
from app.authentication.router import create_access_token
from app.core.config import settings
from app.models.auth import Role, User
from app.models.bulk import BulkJob, BulkMessage
from app.models.chat import ChatMessage, Conversation
from app.models.tenant import Tenant


def _headers_for(user: User) -> dict:
    """Bearer headers for a user created directly in the test session."""
    token = create_access_token(data={"sub": user.email}, expires_delta=timedelta(minutes=30))
    return {"Authorization": f"Bearer {token}"}


def _unique_tenant_id() -> int:
    """An id no other test or fixture is using."""
    return 1_000_000 + (uuid.uuid4().int % 1_000_000_000)


def _new_workspace(db_session) -> int:
    """A workspace of this test's own, not a hardcoded tenant 1."""
    tenant = Tenant(name=f"WS {uuid.uuid4().hex[:8]}")
    db_session.add(tenant)
    db_session.commit()
    db_session.refresh(tenant)
    return tenant.id


def _admin_in(db_session, tenant_id: int) -> User:
    """An admin user inside the given tenant."""
    role = (
        db_session.query(Role)
        .filter(Role.tenant_id == tenant_id, Role.name == "admin")
        .first()
    )
    if role is None:
        role = Role(tenant_id=tenant_id, name="admin")
        db_session.add(role)
        db_session.commit()
        db_session.refresh(role)

    user = User(
        email=f"admin_{uuid.uuid4().hex[:8]}@example.com",
        hashed_password=hash_password("SecurePass123!"),
        name=f"Admin {tenant_id}",
        tenant_id=tenant_id,
        role_id=role.id,
    )
    db_session.add(user)
    db_session.commit()
    db_session.refresh(user)
    return user


def _workspace(db_session, tenant_id: int, resend_key: str = None) -> Tenant:
    """A tenant row with a known id, so path ids in the tests are real."""
    tenant = Tenant(id=tenant_id, name=f"Workspace {tenant_id}", resend_api_key=resend_key)
    db_session.add(tenant)
    db_session.commit()
    db_session.refresh(tenant)
    return tenant


# =============================================================================
# 1. Tenant credential routes refuse another workspace
# =============================================================================

@pytest.mark.asyncio
async def test_tenant_credentials_reject_other_workspace(client: AsyncClient, db_session):
    """
    An admin of workspace 1 must not be able to read or overwrite the
    credentials of workspace 2, and must still be able to manage their own.
    """
    own = _workspace(db_session, _unique_tenant_id())
    victim = _workspace(db_session, _unique_tenant_id(), resend_key="re_victim_key")

    admin = _admin_in(db_session, tenant_id=own.id)
    headers = _headers_for(admin)

    # Read another workspace: not found, the same answer an unused id gets.
    read_other = await client.get(f"/v1/api/tenants/{victim.id}", headers=headers)
    assert read_other.status_code == 404, f"Cross-tenant read answered {read_other.status_code}: {read_other.text}"

    # Overwrite another workspace
    write_other = await client.patch(
        f"/v1/api/tenants/{victim.id}/credentials",
        json={"resend_api_key": "re_attacker_key", "wa_access_token": "attacker_token"},
        headers=headers,
    )
    assert write_other.status_code == 404, f"Cross-tenant write answered {write_other.status_code}: {write_other.text}"

    db_session.refresh(victim)
    assert victim.resend_api_key == "re_victim_key", "Victim workspace credentials were modified"
    assert victim.wa_access_token is None, "Victim workspace WhatsApp token was modified"

    # The admin can still manage their own workspace
    read_own = await client.get(f"/v1/api/tenants/{own.id}", headers=headers)
    assert read_own.status_code == 200, read_own.text

    write_own = await client.patch(
        f"/v1/api/tenants/{own.id}/credentials",
        json={"resend_api_key": "re_own_key"},
        headers=headers,
    )
    assert write_own.status_code == 200, write_own.text
    assert write_own.json()["has_resend_key"] is True


# =============================================================================
# 2. Delivery KPIs are scoped to the caller's tenant
# =============================================================================

@pytest.mark.asyncio
async def test_delivery_kpis_are_tenant_scoped(client: AsyncClient, db_session):
    """
    One workspace sent a message; another delivered one. The KPI endpoint must
    report the first and not the second.
    """
    own_id = _unique_tenant_id()
    other_id = _unique_tenant_id()
    for tenant_id, status in ((own_id, "sent"), (other_id, "delivered")):
        job = BulkJob(tenant_id=tenant_id, template_name="phase1", status="completed")
        db_session.add(job)
        db_session.commit()
        db_session.refresh(job)
        db_session.add(
            BulkMessage(
                job_id=job.id, tenant_id=job.tenant_id, to_number=f"+9190000000{tenant_id}", status=status
            )
        )
        db_session.commit()

    admin = _admin_in(db_session, tenant_id=own_id)
    res = await client.get("/v1/api/analytics/kpis", headers=_headers_for(admin))

    assert res.status_code == 200, res.text
    body = res.json()
    assert body["sent"] == 1, body
    assert body["delivered"] == 0, f"KPI leaked another tenant's messages: {body}"


# =============================================================================
# 3. Sentiment mix is scoped to the caller's tenant
# =============================================================================

@pytest.mark.asyncio
async def test_sentiment_mix_is_tenant_scoped(client: AsyncClient, db_session):
    """
    One workspace has a positive message; another a negative one. The endpoint
    must return only the positive row.
    """
    own_id = _unique_tenant_id()
    other_id = _unique_tenant_id()
    for tenant_id, sentiment in ((own_id, "positive"), (other_id, "negative")):
        conversation = Conversation(
            tenant_id=tenant_id,
            customer_number=f"+9190000000{tenant_id}",
        )
        db_session.add(conversation)
        db_session.commit()
        db_session.refresh(conversation)

        db_session.add(
            ChatMessage(
                tenant_id=tenant_id,
                conversation_id=conversation.id,
                from_number=f"+9190000000{tenant_id}",
                text="phase 1 sentiment fixture",
                sentiment=sentiment,
            )
        )
        db_session.commit()

    admin = _admin_in(db_session, tenant_id=own_id)
    res = await client.get("/v1/api/analytics/sentiment", headers=_headers_for(admin))

    assert res.status_code == 200, res.text
    assert [row["sentiment"] for row in res.json()] == ["positive"], res.text


# =============================================================================
# 4. WhatsApp verification echoes the challenge verbatim
# =============================================================================

@pytest.mark.asyncio
async def test_whatsapp_verification_echoes_challenge(client: AsyncClient):
    """
    Meta compares the echoed challenge byte for byte. A challenge with a leading
    zero used to come back as an integer and fail the handshake.
    """
    challenge = "0123456789"
    res = await client.get(
        "/v1/api/webhooks/whatsapp",
        params={
            "hub.mode": "subscribe",
            "hub.verify_token": settings.WHATSAPP_VERIFY_TOKEN,
            "hub.challenge": challenge,
        },
    )

    assert res.status_code == 200, res.text
    assert res.text == challenge, f"Challenge was altered: {res.text!r}"


# =============================================================================
# 5. Role endpoints receive a User from require_admin()
# =============================================================================

@pytest.mark.asyncio
async def test_role_endpoint_receives_the_authenticated_user(client: AsyncClient, db_session):
    """
    require_admin() used to return True, so every role endpoint raised
    AttributeError on current_user.tenant_id and answered 500.
    """
    admin = _admin_in(db_session, tenant_id=_new_workspace(db_session))

    # The endpoint still resolves the caller from require_admin(), which is what
    # this test is about: it used to return True and every role route raised
    # AttributeError on current_user.tenant_id.
    listed = await client.get("/v1/api/roles/", headers=_headers_for(admin))
    assert listed.status_code == 200, listed.text

    # A name the routes do not check is refused rather than stored.
    res = await client.post(
        "/v1/api/roles/",
        json={"name": "closer", "description": "Phase 1 RBAC regression"},
        headers=_headers_for(admin),
    )
    assert res.status_code == 400, res.text
    assert "closer" in res.json()["detail"]


@pytest.mark.asyncio
async def test_role_endpoint_refuses_non_admin(client: AsyncClient, test_user, make_workspace_user):
    """The same dependency still refuses a user without the admin role."""
    viewer = make_workspace_user(role="viewer", tenant_id=test_user.tenant_id)
    res = await client.post(
        "/v1/api/roles/",
        json={"name": "intruder", "description": "should not be created"},
        headers=_headers_for(viewer),
    )
    assert res.status_code == 403, res.text


# =============================================================================
# 6. The seeder refuses to run without SEED_ADMIN_PASSWORD
# =============================================================================

def test_seeder_requires_a_password(monkeypatch):
    """
    Seed accounts must not get a known default password.
    """
    from app.seeds import seed_database

    monkeypatch.delenv("SEED_ADMIN_PASSWORD", raising=False)
    with pytest.raises(RuntimeError):
        seed_database.seed_password()

    monkeypatch.setenv("SEED_ADMIN_PASSWORD", "short")
    with pytest.raises(RuntimeError):
        seed_database.seed_password()

    monkeypatch.setenv("SEED_ADMIN_PASSWORD", "a-strong-seed-password-1")
    assert seed_database.seed_password() == "a-strong-seed-password-1"


# =============================================================================
# Credentials PATCH: a blank field must not wipe a stored credential
# =============================================================================

@pytest.mark.asyncio
async def test_blank_credentials_are_refused_instead_of_clearing_the_stored_ones(
    client: AsyncClient, db_session, test_user, headers_for
):
    """
    The settings form sends every field it holds. Saving a Resend key used to
    send empty strings for the WhatsApp fields as well, and the endpoint wrote
    them over the stored credentials, so the workspace's WhatsApp number and
    token disappeared because the form had nothing to put there.
    """
    from app.models.tenant import Tenant

    tenant = db_session.query(Tenant).filter(Tenant.id == test_user.tenant_id).one()
    tenant.wa_access_token = "EAAG_keep_me"
    tenant.wa_phone_number_id = "109900000000001"
    db_session.commit()

    res = await client.patch(
        f"/v1/api/tenants/{tenant.id}/credentials",
        json={"resend_api_key": "re_new_key", "wa_access_token": "", "wa_phone_number_id": ""},
        headers=headers_for(test_user),
    )
    assert res.status_code == 422, res.text

    db_session.refresh(tenant)
    assert tenant.wa_access_token == "EAAG_keep_me"
    assert tenant.wa_phone_number_id == "109900000000001"
    # Nothing from the rejected request was written, the Resend key included.
    assert tenant.resend_api_key is None


@pytest.mark.asyncio
async def test_omitted_credentials_are_left_alone(
    client: AsyncClient, db_session, test_user, headers_for
):
    from app.models.tenant import Tenant

    tenant = db_session.query(Tenant).filter(Tenant.id == test_user.tenant_id).one()
    tenant.wa_access_token = "EAAG_keep_me"
    tenant.wa_phone_number_id = "109900000000001"
    db_session.commit()

    res = await client.patch(
        f"/v1/api/tenants/{tenant.id}/credentials",
        json={"resend_api_key": "re_new_key"},
        headers=headers_for(test_user),
    )
    assert res.status_code == 200, res.text

    db_session.refresh(tenant)
    assert tenant.resend_api_key == "re_new_key"
    assert tenant.wa_access_token == "EAAG_keep_me"
    assert tenant.wa_phone_number_id == "109900000000001"
