# tests/unit/test_services.py
import pytest
from unittest.mock import MagicMock

from app.services.email_service import Emailer
from app.api.emailer import send_email_handler, EmailPayload
from app.models.bulk import EmailQueue
from app.services.bulk_service import BulkService
from app.integrations.whatsapp_client import whatsapp_client

# --- 1. The API handler really queues the email ---
#
# This used to assert that a mocked BulkService had been called with the right
# keyword arguments, which is a test of the call, not of the queue: it passed
# with a handler that created nothing. It now runs the handler against a real
# session and checks the row that ends up in the queue, which is what the worker
# and the screen actually read.
def test_email_handler_queues_a_row_the_worker_can_send(db_session, make_workspace_user, mocker):
    owner = make_workspace_user()
    dispatched = mocker.patch("app.api.emailer.send_email_task")

    payload = EmailPayload(
        to_email="test@test.com",
        subject="Welcome",
        template_name="welcome.html",
        context={"name": "Test"},
    )

    result = send_email_handler(
        data=payload,
        service=BulkService(db_session),
        current_user=owner,
    )

    assert result["status"] == "queued"

    job = db_session.query(EmailQueue).filter(EmailQueue.id == result["job_id"]).first()
    assert job is not None, "the handler reported a queued email that does not exist"
    assert job.tenant_id == owner.tenant_id
    assert job.to_email == "test@test.com"
    assert job.subject == "Welcome"
    assert job.template_name == "welcome.html"
    assert job.context == {"name": "Test"}
    assert job.status == "pending"

    # The worker is asked to pick up that exact row, not some other id.
    dispatched.delay.assert_called_once_with(job.id)


# --- 2. Test the Emailer Class (Worker Logic) ---
def test_emailer_sends_via_resend(mocker):
    """
    Test the Emailer class separately. 
    This mocks Resend and Jinja2 to ensure the .send_mail() method works.
    """
    
    # 1. Mock external dependencies to prevent file/network errors
    mocker.patch("app.services.email_service.FileSystemLoader") 
    mocker.patch("app.services.email_service.settings.RESEND_API_KEY", "fake_key")
    
    # 2. Mock the transport, which is the only thing that leaves the process
    mock_resend_send = mocker.patch(
        "app.services.email_service.resend_send_email", return_value={"id": "test_id"}
    )
    
    # 3. Mock Jinja2 Environment
    # We want to mock the .get_template().render() chain
    mock_env_cls = mocker.patch("app.services.email_service.Environment")
    mock_env_instance = mock_env_cls.return_value
    
    mock_template = mocker.Mock()
    mock_template.render.return_value = "<html>Hello World</html>"
    mock_env_instance.get_template.return_value = mock_template

    # 4. Instantiate Emailer
    emailer = Emailer()
    
    # 5. Call send_mail
    emailer.send_mail(
        api_key="fake_key",
        to_email="customer@example.com",
        subject="Hello",
        template_name="test.html"
    )

    # 6. Assertions
    # Verify template was rendered
    mock_template.render.assert_called_once()
    # Verify the send reached the transport with what the template produced
    mock_resend_send.assert_called_once()
    assert mock_resend_send.call_args.kwargs["html"] == "<html>Hello World</html>"
    assert mock_resend_send.call_args.kwargs["api_key"] == "fake_key"


# --- 3. WhatsApp Tests ---
def test_whatsapp_send_success(mocker):
    """
    Test the WhatsApp client wrapper.
    """
    mock_resp = mocker.Mock()
    mock_resp.json.return_value = {"messages": [{"id": "wamid.123"}]}
    mock_resp.status_code = 200
    mock_resp.raise_for_status.return_value = None
    
    mocker.patch("app.integrations.whatsapp_client.requests.post", return_value=mock_resp)    
    result = whatsapp_client.send_template_sync("123456789", "test_token", "9199999999", "hello_world_template")
    
    # 4. Verify response
    assert result["messages"][0]["id"] == "wamid.123"