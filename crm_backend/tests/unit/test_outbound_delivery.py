# tests/unit/test_outbound_delivery.py
"""
Outbound delivery: WhatsApp templates and transactional email.

Every test here walks the whole path a production send takes - route or Celery
task, service, integration client, HTTP request - and mocks only the network
call at the very end. That is the point: the unit tests that came before called
the clients directly with arguments production never supplied, so a missing
api_key, a missing phone_number_id and a template directory outside the package
could all sit in the codebase with a green suite.

What each test pins down:
- the workspace's own WhatsApp number and token reach the Graph API URL/header
- a workspace without WhatsApp credentials fails instead of borrowing the
  platform number
- the workspace's own Resend key reaches the Authorization header
- the platform Resend key is the fallback when the workspace has none
- templates resolve from inside the installed package
- a template name without its extension still finds the file
- a workspace with no Resend key is recorded as failed, never as sent
"""

import uuid
from datetime import timedelta
from unittest.mock import AsyncMock, MagicMock

import pytest

from app.authentication.hashing import hash_password
from app.authentication.router import create_access_token
from app.core.config import settings
from app.models import Tenant, User
from app.models.bulk import BulkJob, BulkMessage, EmailQueue
from app.services.bulk_service import BulkService
from app.services.channel_credentials import CredentialsNotConfigured
from app.services.email_service import Emailer, EmailSuppressed
from app.tasks.email_tasks import process_bulk_email_job, send_email_task
from app.tasks.retry_tasks import retry_failed_bulk_messages

GRAPH_BASE = "https://graph.facebook.com/v17.0"


class SessionShim:
    """
    Stands in for the session a Celery task opens for itself.

    The tasks close their session in a `finally`; closing the test's own
    session would end the transaction the test is inspecting, so `close` is a
    no-op here and every other attribute goes to the real session.
    """

    def __init__(self, session):
        self._session = session

    def __getattr__(self, name):
        return getattr(self._session, name)

    def close(self):
        pass


def _ok_whatsapp_response(wamid: str) -> MagicMock:
    response = MagicMock()
    response.status_code = 200
    response.json.return_value = {"messages": [{"id": wamid}]}
    response.raise_for_status.return_value = None
    return response


def _fake_async_httpx(mocker, response) -> MagicMock:
    """
    Replace the async client the integration builds for itself.

    The test client is an httpx.AsyncClient too, so patching AsyncClient.post
    would intercept the test's own request to the app. Patching the name the
    integration module resolves keeps the interception one level below.
    """
    fake = MagicMock()
    fake.post = AsyncMock(return_value=response)
    fake.__aenter__ = AsyncMock(return_value=fake)
    fake.__aexit__ = AsyncMock(return_value=False)
    mocker.patch("app.integrations.whatsapp_client.httpx.AsyncClient", return_value=fake)
    return fake


# ---------------------------------------------------------------------------
# Fixtures
# ---------------------------------------------------------------------------

@pytest.fixture
def workspace(db_session):
    tenant = Tenant(
        name=f"Acme {uuid.uuid4().hex[:6]}",
        wa_phone_number_id="109900000000001",
        wa_access_token="EAAG_workspace_token",
        resend_api_key="re_workspace_key",
        # A workspace with its own key sends from its own verified address; the
        # identity is resolved before the send, so a workspace without one is
        # refused for that reason and never reaches the template error.
        email_from_address="hello@acme.example",
        email_from_name="Acme",
    )
    db_session.add(tenant)
    db_session.commit()
    db_session.refresh(tenant)
    return tenant


def _consented_customer(db_session, tenant, phone: str):
    """
    A customer who agreed to be messaged.

    Sends are refused without a consent record now, and these tests are about
    which credentials and which number the send uses, not about consent.
    """
    from app.models.auth import User
    from app.models.crm import Contact
    from app.services.consent_service import ConsentService

    owner = db_session.query(User).filter(User.tenant_id == tenant.id).first()
    if owner is None:
        owner = User(
            email=f"owner_{uuid.uuid4().hex[:8]}@example.com",
            hashed_password="x",
            tenant_id=tenant.id,
        )
        db_session.add(owner)
        db_session.commit()
        db_session.refresh(owner)
    contact = Contact(tenant_id=tenant.id, name="Consented", phone=phone, owner_id=owner.id)
    db_session.add(contact)
    db_session.commit()
    db_session.refresh(contact)
    service = ConsentService(db_session)
    service.record(tenant.id, contact.id, "whatsapp", "service", "granted", basis="implied_transaction")
    service.record(
        tenant.id, contact.id, "whatsapp", "marketing", "granted",
        basis="explicit", source="in_person", wording="Yes, send me offers.",
    )
    return contact


@pytest.fixture
def bare_workspace(db_session):
    """A workspace that has configured no outbound credentials at all."""
    tenant = Tenant(name=f"Bare {uuid.uuid4().hex[:6]}")
    db_session.add(tenant)
    db_session.commit()
    db_session.refresh(tenant)
    return tenant


@pytest.fixture
def headers_for(db_session):
    """Build a real login token for a member of the given workspace."""
    from app.core.roles import ROLE_ADMIN, seed_workspace_roles

    def _make(tenant):
        roles = seed_workspace_roles(db_session, tenant.id)
        user = User(
            email=f"owner_{uuid.uuid4().hex[:8]}@acme.test",
            hashed_password=hash_password("SecurePass123!"),
            name="Workspace Owner",
            tenant_id=tenant.id,
            role_id=roles[ROLE_ADMIN].id,
        )
        db_session.add(user)
        db_session.commit()

        token = create_access_token(
            data={"sub": user.email, "id": user.id, "tenant_id": user.tenant_id},
            expires_delta=timedelta(minutes=30),
        )
        return {"Authorization": f"Bearer {token}"}

    return _make


def _consented_email_customer(db_session, tenant, address: str):
    """
    A customer who agreed to marketing email.

    The bulk email path now asks the same consent question the WhatsApp path
    asks, so a test about credentials has to supply the answer it would have in
    production.
    """
    from app.models.auth import User
    from app.models.crm import Contact
    from app.services.consent_service import ConsentService

    owner = db_session.query(User).filter(User.tenant_id == tenant.id).first()
    if owner is None:
        owner = User(
            email=f"owner_{uuid.uuid4().hex[:8]}@example.com",
            hashed_password="x",
            tenant_id=tenant.id,
        )
        db_session.add(owner)
        db_session.commit()
        db_session.refresh(owner)

    contact = Contact(
        tenant_id=tenant.id, name="Email reader", email=address, owner_id=owner.id
    )
    db_session.add(contact)
    db_session.commit()
    db_session.refresh(contact)
    ConsentService(db_session).record(
        tenant.id, contact.id, "email", "marketing", "granted",
        basis="explicit", source="in_person", wording="Email me offers",
    )
    return contact


# ---------------------------------------------------------------------------
# WhatsApp: the route
# ---------------------------------------------------------------------------

@pytest.mark.asyncio
async def test_template_route_sends_from_the_workspaces_own_number(
    client, workspace, headers_for, mocker, db_session
):
    _consented_customer(db_session, workspace, "+919999999999")
    fake = _fake_async_httpx(mocker, _ok_whatsapp_response("wamid.route"))

    response = await client.post(
        "/v1/api/whatsapp/send-template",
        json={"to": "919999999999", "template_name": "hello_world"},
        headers=headers_for(workspace),
    )

    assert response.status_code == 200, response.text
    assert fake.post.call_count == 1
    assert fake.post.call_args.args[0] == f"{GRAPH_BASE}/{workspace.wa_phone_number_id}/messages"
    assert fake.post.call_args.kwargs["headers"]["Authorization"] == "Bearer EAAG_workspace_token"


@pytest.mark.asyncio
async def test_template_route_refuses_a_workspace_without_whatsapp_credentials(
    client, bare_workspace, headers_for, mocker
):
    fake = _fake_async_httpx(mocker, _ok_whatsapp_response("wamid.never"))

    response = await client.post(
        "/v1/api/whatsapp/send-template",
        json={"to": "919999999999", "template_name": "hello_world"},
        headers=headers_for(bare_workspace),
    )

    assert response.status_code == 400
    assert "WhatsApp credentials" in response.text
    fake.post.assert_not_called()


# ---------------------------------------------------------------------------
# WhatsApp: the bulk worker
# ---------------------------------------------------------------------------

def test_bulk_job_sends_with_the_jobs_workspace_credentials(db_session, workspace, mocker):
    _consented_customer(db_session, workspace, "919000000001")
    job = BulkJob(
        tenant_id=workspace.id,
        template_name="promo",
        language_code="en_US",
        channel="whatsapp",
        status="queued",
    )
    db_session.add(job)
    db_session.commit()
    db_session.add(BulkMessage(job_id=job.id, tenant_id=job.tenant_id, to_number="919000000001", status="pending"))
    db_session.commit()

    post = mocker.patch(
        "app.integrations.whatsapp_client.requests.post",
        return_value=_ok_whatsapp_response("wamid.bulk"),
    )
    mocker.patch("app.services.bulk_service.time.sleep")

    finished = BulkService(db_session).run_job(job.id)

    assert post.call_count == 1
    assert post.call_args.args[0] == f"{GRAPH_BASE}/{workspace.wa_phone_number_id}/messages"
    assert post.call_args.kwargs["headers"]["Authorization"] == "Bearer EAAG_workspace_token"
    assert finished.status == "completed"


def test_bulk_job_without_whatsapp_credentials_sends_nothing(db_session, bare_workspace, mocker):
    job = BulkJob(
        tenant_id=bare_workspace.id,
        template_name="promo",
        language_code="en_US",
        channel="whatsapp",
        status="queued",
    )
    db_session.add(job)
    db_session.commit()
    db_session.add(BulkMessage(job_id=job.id, tenant_id=job.tenant_id, to_number="919000000003", status="pending"))
    db_session.commit()

    post = mocker.patch("app.integrations.whatsapp_client.requests.post")

    with pytest.raises(CredentialsNotConfigured):
        BulkService(db_session).run_job(job.id)

    post.assert_not_called()


def test_retry_worker_resends_whatsapp_from_the_workspace_number(db_session, workspace, mocker):
    job = BulkJob(
        tenant_id=workspace.id,
        template_name="promo",
        language_code="en_US",
        channel="whatsapp",
        status="running",
    )
    message = BulkMessage(tenant_id=workspace.id, to_number="919000000002", status="failed", attempts=1)
    message.job = job
    db_session.add_all([job, message])
    db_session.commit()

    mocker.patch("app.tasks.retry_tasks.worker_session", return_value=SessionShim(db_session))
    post = mocker.patch(
        "app.integrations.whatsapp_client.requests.post",
        return_value=_ok_whatsapp_response("wamid.retry"),
    )

    retry_failed_bulk_messages()

    assert post.call_count == 1
    assert post.call_args.args[0] == f"{GRAPH_BASE}/{workspace.wa_phone_number_id}/messages"
    assert post.call_args.kwargs["headers"]["Authorization"] == "Bearer EAAG_workspace_token"


# ---------------------------------------------------------------------------
# Email: the queue worker
# ---------------------------------------------------------------------------

def test_email_task_sends_with_the_workspaces_resend_key(db_session, workspace, mocker, resend_stub):
    email_job = EmailQueue(
        tenant_id=workspace.id,
        to_email="customer@example.com",
        subject="Welcome aboard",
        template_name="welcome_email.html",
        context={"name": "Ada", "sent_at": "now"},
        status="pending",
    )
    db_session.add(email_job)
    db_session.commit()

    mocker.patch("app.tasks.email_tasks.worker_session", return_value=SessionShim(db_session))
    # Only the socket-level call is faked: the real Resend client builds the
    # request, and the real Jinja environment renders the template.

    send_email_task(email_job.id)

    assert len(resend_stub.requests) == 1
    assert resend_stub.requests[-1]["headers"]["Authorization"] == "Bearer re_workspace_key"
    payload = resend_stub.requests[-1]["json"]
    assert payload["to"] == ["customer@example.com"]
    assert payload["subject"] == "Welcome aboard"
    # The template was found and rendered, not just looked up.
    assert "Hello Ada" in payload["html"]


def test_bulk_email_job_sends_with_the_workspaces_resend_key(db_session, workspace, mocker, resend_stub):
    job = BulkJob(
        tenant_id=workspace.id,
        template_name="welcome_email.html",
        channel="email",
        email_subject="Our newsletter",
        status="queued",
    )
    db_session.add(job)
    db_session.commit()
    db_session.add(BulkMessage(job_id=job.id, tenant_id=job.tenant_id, to_number="reader@example.com", status="pending"))
    db_session.commit()
    _consented_email_customer(db_session, workspace, "reader@example.com")

    mocker.patch("app.tasks.email_tasks.worker_session", return_value=SessionShim(db_session))
    mocker.patch("app.tasks.email_tasks.time.sleep")

    process_bulk_email_job(job.id)

    assert len(resend_stub.requests) == 1
    assert resend_stub.requests[-1]["headers"]["Authorization"] == "Bearer re_workspace_key"
    assert resend_stub.requests[-1]["json"]["to"] == ["reader@example.com"]


def test_email_falls_back_to_the_platform_key(db_session, bare_workspace, mocker, resend_stub):
    mocker.patch.object(settings, "RESEND_API_KEY", "re_platform_key")
    # A workspace with no key of its own sends on the platform identity, which
    # the product refuses until the platform's sending domain is verified. This
    # test is about which credential is used, so it asserts the verified case.
    mocker.patch.object(settings, "PLATFORM_SENDING_DOMAIN_VERIFIED", True)

    Emailer().send_mail(
        db=db_session,
        tenant_id=bare_workspace.id,
        to_email="customer@example.com",
        subject="Welcome aboard",
        template_name="welcome_email.html",
        context={"name": "Ada", "sent_at": "now"},
    )

    assert len(resend_stub.requests) == 1
    assert resend_stub.requests[-1]["headers"]["Authorization"] == "Bearer re_platform_key"
    # And it leaves as the workspace, on the platform's dedicated sending
    # subdomain, rather than as one constant for the whole product.
    from_header = resend_stub.requests[-1]["json"]["from"]
    assert from_header.startswith(f"{bare_workspace.name} <")
    assert from_header.endswith(f"@{settings.PLATFORM_SENDING_DOMAIN}>")


# ---------------------------------------------------------------------------
# Templates ship with the package
# ---------------------------------------------------------------------------

def test_templates_resolve_from_inside_the_package():
    env = Emailer().template_env

    rendered = env.get_template("welcome_email.html").render(name="Ada", sent_at="now")
    assert "Hello Ada" in rendered


# ---------------------------------------------------------------------------
# A name without its extension still resolves
# ---------------------------------------------------------------------------

def test_template_name_without_the_extension_still_sends(db_session, workspace, mocker, resend_stub):
    """
    The finance page queued template_name "invoice_email" while the file is
    invoice_email.html, so every invoice email died with TemplateNotFound.
    """
    email_job = EmailQueue(
        tenant_id=workspace.id,
        to_email="billing@example.com",
        subject="Invoice 12",
        template_name="invoice_email",
        context={
            "invoice_id": 12,
            "name": "billing@example.com",
            "amount_due": "INR 4,500.00",
            "due_date": "01/02/2027",
        },
        status="pending",
    )
    db_session.add(email_job)
    db_session.commit()

    mocker.patch("app.tasks.email_tasks.worker_session", return_value=SessionShim(db_session))

    send_email_task(email_job.id)

    assert len(resend_stub.requests) == 1
    html = resend_stub.requests[-1]["json"]["html"]
    # Rendered from the real file, with the invoice in it - not an empty shell.
    assert "billing@example.com" in html
    assert "INR 4,500.00" in html
    assert "01/02/2027" in html
    db_session.refresh(email_job)
    assert email_job.status == "sent"


def test_unknown_template_fails_the_job_instead_of_sending_nothing(db_session, workspace, mocker, resend_stub):
    email_job = EmailQueue(
        tenant_id=workspace.id,
        to_email="billing@example.com",
        subject="Invoice 12",
        template_name="no_such_template",
        context={},
        status="pending",
    )
    db_session.add(email_job)
    db_session.commit()

    mocker.patch("app.tasks.email_tasks.worker_session", return_value=SessionShim(db_session))

    # The task's outer handler records the failure and stops; nothing is sent
    # and the job does not claim success.
    send_email_task(email_job.id)

    db_session.refresh(email_job)
    assert resend_stub.requests == []
    assert email_job.status != "sent"
    assert "no_such_template" in (email_job.last_error or "")


# ---------------------------------------------------------------------------
# A workspace with no Resend key is not "sent"
# ---------------------------------------------------------------------------

def test_send_mail_raises_when_the_workspace_has_no_key(db_session, bare_workspace, mocker, resend_stub):
    mocker.patch.object(settings, "RESEND_API_KEY", None)

    with pytest.raises(EmailSuppressed):
        Emailer().send_mail(
            db=db_session,
            tenant_id=bare_workspace.id,
            to_email="customer@example.com",
            subject="Welcome aboard",
            template_name="welcome_email.html",
            context={"name": "Ada", "sent_at": "now"},
        )

    assert resend_stub.requests == []


def test_email_task_records_a_suppressed_send_as_failed(db_session, bare_workspace, mocker, resend_stub):
    mocker.patch.object(settings, "RESEND_API_KEY", None)
    email_job = EmailQueue(
        tenant_id=bare_workspace.id,
        to_email="customer@example.com",
        subject="Welcome aboard",
        template_name="welcome_email.html",
        context={"name": "Ada", "sent_at": "now"},
        status="pending",
    )
    db_session.add(email_job)
    db_session.commit()

    mocker.patch("app.tasks.email_tasks.worker_session", return_value=SessionShim(db_session))

    send_email_task(email_job.id)

    db_session.refresh(email_job)
    assert email_job.status == "failed"
    assert "Resend API key" in (email_job.last_error or "")
    assert email_job.attempts == 0  # a missing key is not a retryable failure
    assert resend_stub.requests == []


def test_bulk_email_records_a_suppressed_send_as_failed(db_session, bare_workspace, mocker, resend_stub):
    mocker.patch.object(settings, "RESEND_API_KEY", None)
    job = BulkJob(
        tenant_id=bare_workspace.id,
        template_name="welcome_email.html",
        channel="email",
        email_subject="Our newsletter",
        status="queued",
    )
    db_session.add(job)
    db_session.commit()
    db_session.add(BulkMessage(job_id=job.id, tenant_id=job.tenant_id, to_number="reader@example.com", status="pending"))
    db_session.commit()
    _consented_email_customer(db_session, bare_workspace, "reader@example.com")

    mocker.patch("app.tasks.email_tasks.worker_session", return_value=SessionShim(db_session))
    mocker.patch("app.tasks.email_tasks.time.sleep")

    process_bulk_email_job(job.id)

    message = db_session.query(BulkMessage).filter(BulkMessage.job_id == job.id).one()
    assert message.status == "failed"
    assert "Resend API key" in (message.last_error or "")
    assert resend_stub.requests == []
