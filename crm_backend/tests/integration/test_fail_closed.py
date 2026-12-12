# tests/integration/test_fail_closed.py
"""
When a check breaks, the answer is no.

The audit's rule is "failures deny, never allow": a consent lookup, a module
lookup or a role lookup that raises must not become a send, a 200, or a
permission. The dangerous shape is a try/except that swallows the error and
carries on with the permissive branch, so each of these tests breaks the check
on purpose and reads what the API did.
"""

import uuid
from unittest.mock import MagicMock

import pytest
from httpx import ASGITransport, AsyncClient

from app.database import get_db, get_identity_db
from app.main import app

from app.models.crm import Contact
from app.services.consent_service import ConsentService
from app.services.module_service import is_enabled

pytestmark = pytest.mark.asyncio


def _client(db_session) -> AsyncClient:
    """
    A client that hands back the response instead of re-raising.

    The default transport re-raises an unhandled exception inside the test,
    which would hide the thing being checked: what the caller receives. It also
    points the app at the test's own session, the way the shared fixture does.
    """
    def override_get_db():
        yield db_session

    app.dependency_overrides[get_db] = override_get_db
    app.dependency_overrides[get_identity_db] = override_get_db
    return AsyncClient(
        transport=ASGITransport(app=app, raise_app_exceptions=False), base_url="http://test"
    )


async def test_a_broken_consent_lookup_does_not_send(
    auth_headers, db_session, test_user, monkeypatch
):
    # WhatsApp credentials, so the request reaches the consent check rather than
    # stopping at "this workspace cannot send at all".
    from app.models.tenant import Tenant

    tenant = db_session.query(Tenant).filter(Tenant.id == test_user.tenant_id).one()
    tenant.wa_phone_number_id = "109900000000001"
    tenant.wa_access_token = "EAAG_test"
    db_session.add(tenant)
    db_session.commit()

    contact = Contact(
        tenant_id=test_user.tenant_id,
        name="Consent Broken",
        phone=f"+1555{uuid.uuid4().int % 10_000_000:07d}",
        owner_id=test_user.id,
    )
    db_session.add(contact)
    db_session.commit()
    db_session.refresh(contact)

    send = MagicMock()
    monkeypatch.setattr(
        "app.api.whatsapp.send_template_message", send, raising=False
    )

    def explode(*_args, **_kwargs):
        raise RuntimeError("consent store unavailable")

    monkeypatch.setattr(ConsentService, "allows", explode)

    async with _client(db_session) as c:
        res = await c.post(
        "/v1/api/whatsapp/send-template",
        json={
            "to": contact.phone,
            "template_name": "order_ready",
            "language_code": "en_US",
            "components": [],
        },
        headers=auth_headers,
        )

    assert res.status_code >= 500, res.text
    send.assert_not_called()


async def test_a_broken_module_lookup_closes_the_route(auth_headers, db_session, monkeypatch):
    def explode(*_args, **_kwargs):
        raise RuntimeError("module store unavailable")

    monkeypatch.setattr("app.core.module_gate.is_enabled", explode)

    async with _client(db_session) as c:
        res = await c.get("/v1/api/deals/", headers=auth_headers)

    assert res.status_code >= 500, res.text


async def test_a_broken_module_lookup_is_not_a_404_that_reads_as_absent(
    auth_headers, db_session, monkeypatch
):
    """
    A 404 would be a lie here: the workspace does have the module, the check
    failed. A server error is the honest answer, and it is still a refusal.
    """
    def explode(*_args, **_kwargs):
        raise RuntimeError("module store unavailable")

    monkeypatch.setattr("app.core.module_gate.is_enabled", explode)

    async with _client(db_session) as c:
        res = await c.get("/v1/api/deals/", headers=auth_headers)
    assert res.status_code != 200
    assert res.status_code != 404
