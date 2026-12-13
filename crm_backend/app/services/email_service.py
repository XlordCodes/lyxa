# app/services/email_service.py
"""
Module: Email Service
Context: Pod C - Notifications

Handles transactional email delivery via Resend.
Includes Jinja2 template rendering and automatic retries for API resilience.
"""

import logging
from pathlib import Path
from typing import Any, Dict, List, Optional
from jinja2 import Environment, FileSystemLoader, TemplateNotFound, select_autoescape
from sqlalchemy.orm import Session

from app.core.config import settings
from app.integrations.email_client import send_email as resend_send_email
from app.services.channel_credentials import resend_api_key
from app.services.sender_identity import sender_identity

logger = logging.getLogger(__name__)


class EmailSuppressed(Exception):
    """
    The workspace has no Resend key, so the message was never sent.

    Raised rather than returned: a caller that gets nothing back cannot tell a
    suppressed send from a delivered one, and the queue used to record the
    former as "sent". Callers mark the job failed with this reason instead.
    """

# Templates ship inside the package: app/services/email_service.py -> app/templates
TEMPLATE_DIR = Path(__file__).resolve().parent.parent / "templates"

# Sends go through app/integrations/email_client.py: one POST with a 15 second
# timeout and one retry. The key is passed per call, so concurrent sends for
# different workspaces can no longer pick up each other's credentials, and no
# lock is needed.

class Emailer:
    """
    Singleton-style service for handling email dispatch.
    """
    def __init__(self):
        self.template_env = Environment(
            loader=FileSystemLoader(str(TEMPLATE_DIR)),
            autoescape=select_autoescape(["html", "xml"])
        )

    def _template_file(self, template_name: str) -> str:
        """
        Resolve a template name to a file in app/templates.

        Callers pass the stem ("invoice_email") as often as the filename, and a
        stem used to reach Jinja as-is and raise TemplateNotFound on every send.
        """
        for candidate in (template_name, f"{template_name}.html"):
            try:
                self.template_env.get_template(candidate)
                return candidate
            except TemplateNotFound:
                continue
        raise TemplateNotFound(template_name)

    def send_mail(
        self,
        *,
        db: Optional[Session] = None,
        tenant_id: Optional[int] = None,
        api_key: Optional[str] = None,
        to_email: str,
        subject: str,
        template_name: str,
        context: Optional[Dict[str, Any]] = None,
        from_email: Optional[str] = None,
        extra_headers: Optional[Dict[str, str]] = None,
        attachments: Optional[List[Dict[str, str]]] = None,
    ):
        """
        Renders a template and sends an email via Resend for the supplied tenant.

        Pass ``db`` and ``tenant_id`` and the tenant's own Resend key is used,
        falling back to the platform key when the workspace has not set one.
        ``api_key`` stays available for callers that already hold a resolved key.
        """
        if api_key is None and db is not None:
            api_key = resend_api_key(db, tenant_id)

        if not api_key:
            logger.warning(f"Resend API key missing. Email to {to_email} suppressed.")
            raise EmailSuppressed(
                "No Resend API key configured for this workspace; the email was not sent."
            )

        # The From header is the workspace's identity, not a constant: its own
        # verified address when it has its own key, otherwise a per-workspace
        # local part on the platform's dedicated sending subdomain.
        if from_email:
            sender = from_email
        elif db is not None and tenant_id is not None:
            sender = sender_identity(db, tenant_id).header
        else:
            sender = settings.DEFAULT_SENDER_EMAIL or "onboarding@resend.dev"
        
        try:
            # 1. Render Template
            # For bulk campaigns, template_name='custom' means the body is
            # user-supplied HTML passed via context['body']. We skip Jinja
            # rendering to avoid TemplateNotFound and double-escaping.
            if template_name == "custom":
                raw_body = (context or {}).get("body", "")
                html_content = f"""<!DOCTYPE html>
<html><head><meta charset="utf-8"></head>
<body style="font-family:sans-serif;line-height:1.6;color:#333;max-width:600px;margin:0 auto;padding:20px">
{raw_body}
</body></html>"""
            else:
                template = self.template_env.get_template(self._template_file(template_name))
                html_content = template.render(context or {})
            
            # 2. Send. The client owns the timeout and the single retry.
            response = resend_send_email(
                api_key=api_key,
                sender=sender,
                to=to_email,
                subject=subject,
                html=html_content,
                extra_headers=extra_headers,
                attachments=attachments,
            )
            
            logger.info(f"✅ Email sent to {to_email} (Template: {template_name}) - Resend ID: {response.get('id', 'unknown')}")
            
        except Exception as e:
            logger.error(f"❌ Email Failed to {to_email}: {str(e)}")
            raise # Re-raise to trigger Tenacity retry
