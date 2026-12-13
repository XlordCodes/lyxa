"""
What a recipient sees on the From line.

Two workspaces, two identities: one on its own verified domain with its own
Resend key, one on the platform key sending from the platform's dedicated
sending subdomain. The payload captured here is the JSON body the client would
POST to Resend, so this is the message as it leaves, not a description of it.
"""
import httpx
import pytest

from app.core.config import settings
from app.integrations import email_client
from app.models.tenant import Tenant
from app.services.email_service import Emailer
from app.services.sender_identity import (
    SenderIdentityNotConfigured,
    SendingMode,
    platform_domain_problem,
    sender_identity,
)


class _RecordingClient:
    """Stands in for httpx.Client and keeps the JSON body of every send."""

    calls: list = []

    def __init__(self, *args, **kwargs):
        pass

    def __enter__(self):
        return self

    def __exit__(self, *args):
        return False

    def post(self, url, json=None, headers=None):
        _RecordingClient.calls.append({"url": url, "json": json, "headers": headers})
        return httpx.Response(200, json={"id": "recorded"}, request=httpx.Request("POST", url))


@pytest.fixture(autouse=True)
def platform_domain_is_verified(monkeypatch):
    """A verified domain, so the platform-mode tests exercise the identity, not the refusal."""
    monkeypatch.setattr(settings, "PLATFORM_SENDING_DOMAIN", "send.northstar.app")
    monkeypatch.setattr(settings, "PLATFORM_SENDING_DOMAIN_VERIFIED", True)


@pytest.fixture
def recorded_sends(monkeypatch):
    _RecordingClient.calls = []
    monkeypatch.setattr(email_client.httpx, "Client", _RecordingClient)
    return _RecordingClient.calls


def _tenant(db, tenant_id):
    return db.query(Tenant).filter(Tenant.id == tenant_id).first()


def _send(db, tenant_id, template_name="custom"):
    Emailer().send_mail(
        db=db,
        tenant_id=tenant_id,
        to_email="buyer@example.com",
        subject="An update",
        template_name=template_name,
        context={"body": "<p>hello</p>"},
    )


def test_a_workspace_on_the_platform_key_sends_from_its_own_name_on_our_subdomain(db_session, test_user, recorded_sends):
    tenant = _tenant(db_session, test_user.tenant_id)
    tenant.resend_api_key = None
    tenant.email_from_name = "Acme Traders"
    db_session.commit()

    _send(db_session, tenant.id)

    assert recorded_sends, "nothing was sent"
    from_header = recorded_sends[0]["json"]["from"]
    # The local part is the workspace's slug, so two workspaces cannot collide
    # on one address, and it stays put when a display name changes.
    slug = tenant.name.lower().replace(" ", "-")
    assert from_header == f"Acme Traders <{slug}@{settings.PLATFORM_SENDING_DOMAIN}>"
    # Never a bare domain: the platform's own apex must not carry customer mail.
    assert from_header.count("@") == 1
    domain = from_header.split("@")[1].rstrip(">")
    assert domain.count(".") >= 2


def test_a_workspace_with_its_own_key_sends_as_itself(db_session, test_user, recorded_sends):
    tenant = _tenant(db_session, test_user.tenant_id)
    tenant.resend_api_key = "re_workspace_own_key"
    tenant.email_from_address = "hello@acme.in"
    tenant.email_from_name = "Acme"
    db_session.commit()

    _send(db_session, tenant.id)

    assert recorded_sends[0]["json"]["from"] == "Acme <hello@acme.in>"
    identity = sender_identity(db_session, tenant.id)
    assert identity.mode is SendingMode.OWN_DOMAIN
    assert identity.address == "hello@acme.in"


def test_the_display_name_is_the_workspaces_to_set(db_session, test_user, recorded_sends):
    tenant = _tenant(db_session, test_user.tenant_id)
    tenant.resend_api_key = None
    tenant.email_from_name = "Acme: Traders"
    db_session.commit()

    _send(db_session, tenant.id)

    # A name with characters a header token cannot carry is quoted, not dropped.
    assert recorded_sends[0]["json"]["from"].startswith('"Acme: Traders" <')


def test_a_workspace_with_its_own_key_and_no_address_is_refused(db_session, test_user):
    tenant = _tenant(db_session, test_user.tenant_id)
    tenant.resend_api_key = "re_workspace_own_key"
    tenant.email_from_address = None
    db_session.commit()

    with pytest.raises(SenderIdentityNotConfigured) as refused:
        sender_identity(db_session, tenant.id)
    assert "no sending address" in str(refused.value)


def test_an_unverified_platform_domain_refuses_rather_than_sending(monkeypatch, db_session, test_user):
    """
    The default. A placeholder domain that nobody verified would bounce, and the
    sender would never hear about it, so the send is refused with the reason.
    """
    tenant = _tenant(db_session, test_user.tenant_id)
    tenant.resend_api_key = None
    db_session.commit()

    monkeypatch.setattr(settings, "PLATFORM_SENDING_DOMAIN_VERIFIED", False)
    with pytest.raises(SenderIdentityNotConfigured) as refused:
        sender_identity(db_session, tenant.id)
    assert "has not been confirmed" in str(refused.value)


def test_the_platform_domain_must_be_a_subdomain(monkeypatch, db_session, test_user):
    tenant = _tenant(db_session, test_user.tenant_id)
    tenant.resend_api_key = None
    db_session.commit()

    monkeypatch.setattr(settings, "PLATFORM_SENDING_DOMAIN", "northstar.app")
    assert platform_domain_problem("northstar.app") is not None
    with pytest.raises(SenderIdentityNotConfigured) as refused:
        sender_identity(db_session, tenant.id)
    assert "not a subdomain" in str(refused.value)

    monkeypatch.setattr(settings, "PLATFORM_SENDING_DOMAIN", "send.northstar.app")
    assert platform_domain_problem("send.northstar.app") is None


@pytest.mark.asyncio
async def test_the_settings_response_says_which_mode_a_workspace_is_in(client, auth_headers, db_session, test_user):
    tenant = _tenant(db_session, test_user.tenant_id)
    tenant.resend_api_key = None
    db_session.commit()

    response = await client.get(f"/v1/api/tenants/{tenant.id}", headers=auth_headers)
    assert response.status_code == 200, response.text
    assert response.json()["sending_mode"] == "platform"
