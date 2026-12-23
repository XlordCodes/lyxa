# app/services/whatsapp_template_service.py
"""
Module: WhatsApp Template Service
Context: Pod C - Integrations

The lifecycle of a message template: written here, submitted to Meta, then read
back until Meta approves or refuses it.

Why this exists as a service and not as three routes: the rules are Meta's, and
they are the same rules whether a template is submitted from the API today or by
a scheduled sync tomorrow.

- A template name is lower case, digits and underscores. Meta refuses anything
  else, so it is refused here first, with a message the author can act on.
- A template body's variables are numbered from 1 with no gaps, and Meta will
  not accept a template whose variables have no example values. Both are checked
  before the network call.
- Submitting is only possible from DRAFT or REJECTED. Submitting twice is how a
  workspace ends up with two templates Meta treats as one.
- Status and rejection reasons come from Meta and are stored verbatim. Nothing
  here interprets them: the person who wrote the template reads Meta's words.

The sync updates only rows this workspace created. It never imports Meta's whole
catalogue, because a workspace that has been running for a year has hundreds of
templates there and none of them are this product's business.
"""

import logging
import re
from datetime import datetime, timezone
from typing import Any, Dict, List, Optional

from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.integrations.whatsapp_client import WhatsAppAPIError, whatsapp_client
from app.models.tenant import Tenant
from app.models.whatsapp_template import (
    SUBMITTABLE_STATUSES,
    TEMPLATE_CATEGORIES,
    WhatsAppTemplate,
)
from app.services.channel_credentials import (
    CredentialsNotConfigured,
    whatsapp_credentials,
)

logger = logging.getLogger(__name__)

#: Meta's template name rule.
NAME_PATTERN = re.compile(r"^[a-z0-9_]{1,512}$")

#: A body placeholder, {{1}}.
PLACEHOLDER = re.compile(r"\{\{\s*(\d+)\s*\}\}")

COMPONENT_TYPES = ("HEADER", "BODY", "FOOTER", "BUTTONS")


class TemplateError(Exception):
    """A template request that cannot be carried out. Carries an HTTP status."""

    status_code = 400

    def __init__(self, message: str, status_code: Optional[int] = None):
        super().__init__(message)
        if status_code is not None:
            self.status_code = status_code


class TemplateNotFound(TemplateError):
    status_code = 404


class TemplateStateError(TemplateError):
    """The template exists but is not in a state this action allows."""

    status_code = 409


class TemplateNotConfigured(TemplateError):
    """The workspace has no WhatsApp Business Account to submit to."""

    status_code = 400


def validate_name(name: str) -> str:
    """The name Meta accepts: lower case letters, digits and underscores."""
    if not isinstance(name, str) or not NAME_PATTERN.match(name):
        raise TemplateError(
            "A template name is lower case letters, digits and underscores, "
            "up to 512 characters, for example 'order_dispatched'."
        )
    return name


def validate_category(category: str) -> str:
    """The category in Meta's spelling, or a sentence naming the ones it takes."""
    value = (category or "").strip().upper()
    if value not in TEMPLATE_CATEGORIES:
        raise TemplateError(
            f"Category must be one of {', '.join(TEMPLATE_CATEGORIES)}."
        )
    return value


def validate_components(components: Any) -> List[Dict[str, Any]]:
    """
    The parts of the message, checked the way Meta checks them.

    Returns the components unchanged: this is a gate, not a translator, so what
    is stored is what will be submitted.
    """
    if not isinstance(components, list) or not components:
        raise TemplateError("A template needs at least a BODY component.")

    bodies = []
    for component in components:
        if not isinstance(component, dict):
            raise TemplateError("Each component is an object with a type.")
        kind = str(component.get("type") or "").upper()
        if kind not in COMPONENT_TYPES:
            raise TemplateError(
                f"Component type '{component.get('type')}' is not one of {', '.join(COMPONENT_TYPES)}."
            )
        if kind == "BODY":
            bodies.append(component)

    if len(bodies) != 1:
        raise TemplateError("A template has exactly one BODY component.")

    body = bodies[0]
    text = body.get("text")
    if not isinstance(text, str) or not text.strip():
        raise TemplateError("The BODY component needs text.")

    numbers = [int(match) for match in PLACEHOLDER.findall(text)]
    if numbers:
        # Meta numbers variables from 1 with no gaps: {{1}}, {{2}}, ...
        expected = list(range(1, max(numbers) + 1))
        if sorted(set(numbers)) != expected:
            raise TemplateError(
                "Body variables are numbered from {{1}} upwards with no gaps; "
                f"this one uses {sorted(set(numbers))}."
            )

        example = (body.get("example") or {}).get("body_text")
        values = example[0] if isinstance(example, list) and example else None
        if not isinstance(values, list) or len(values) < len(expected):
            raise TemplateError(
                "Meta will not review a template whose variables have no examples. "
                f"Give {len(expected)} example value(s) in the BODY component's "
                "example.body_text."
            )

    return components


class WhatsAppTemplateService:
    """Template lifecycle for one workspace."""

    def __init__(self, db: Session, client=None):
        self.db = db
        # Injected in tests; the module's client otherwise.
        self.client = client or whatsapp_client

    # --- reads -------------------------------------------------------------

    def list(self, tenant_id: int) -> List[WhatsAppTemplate]:
        """Every template this workspace wrote, by name and then language."""
        return (
            self.db.query(WhatsAppTemplate)
            .filter(WhatsAppTemplate.tenant_id == tenant_id)
            .order_by(WhatsAppTemplate.name, WhatsAppTemplate.language)
            .all()
        )

    def get(self, tenant_id: int, template_id: int) -> WhatsAppTemplate:
        """The template, or a 404. Another workspace's id answers the same way."""
        row = (
            self.db.query(WhatsAppTemplate)
            .filter(
                WhatsAppTemplate.id == template_id,
                WhatsAppTemplate.tenant_id == tenant_id,
            )
            .first()
        )
        if row is None:
            # 404 rather than 403 for another workspace's id, the same rule the
            # rest of the API follows.
            raise TemplateNotFound("Template not found")
        return row

    def find(self, tenant_id: int, name: str, language: str) -> Optional[WhatsAppTemplate]:
        """The template with this name and language, or None."""
        return (
            self.db.query(WhatsAppTemplate)
            .filter(
                WhatsAppTemplate.tenant_id == tenant_id,
                WhatsAppTemplate.name == name,
                WhatsAppTemplate.language == language,
            )
            .first()
        )

    # --- writes ------------------------------------------------------------

    def create_draft(
        self,
        tenant_id: int,
        name: str,
        category: str,
        components: Any,
        language: str = "en_US",
        user_id: Optional[int] = None,
    ) -> WhatsAppTemplate:
        """
        Write a draft, checked by Meta's rules before anything is submitted.

        A name and language the workspace already uses is refused here and by
        the unique constraint, which is what catches two drafts racing past the
        lookup.
        """
        name = validate_name((name or "").strip())
        category = validate_category(category)
        language = (language or "en_US").strip() or "en_US"
        components = validate_components(components)

        if self.find(tenant_id, name, language) is not None:
            raise TemplateStateError(
                f"This workspace already has a template called '{name}' in {language}."
            )

        row = WhatsAppTemplate(
            tenant_id=tenant_id,
            name=name,
            language=language,
            category=category,
            status="DRAFT",
            components=components,
            created_by=user_id,
        )
        self.db.add(row)
        try:
            self.db.commit()
        except IntegrityError:
            # Two drafts raced past the lookup above; the unique constraint is
            # the real guard.
            self.db.rollback()
            raise TemplateStateError(
                f"This workspace already has a template called '{name}' in {language}."
            )
        self.db.refresh(row)
        return row

    async def submit(self, tenant_id: int, template_id: int) -> WhatsAppTemplate:
        """
        Send the draft to Meta for review.

        A rejected template can be edited and resubmitted, which is what
        SUBMITTABLE_STATUSES allows; a pending or approved one cannot, because
        Meta already holds a version of it.
        """
        row = self.get(tenant_id, template_id)

        if row.status not in SUBMITTABLE_STATUSES:
            raise TemplateStateError(
                f"'{row.name}' is {row.status}; only a draft or a rejected template can be submitted."
            )

        waba_id, access_token = self._waba_credentials(tenant_id)

        try:
            response = await self.client.create_template(
                waba_id=waba_id,
                access_token=access_token,
                name=row.name,
                language=row.language,
                category=row.category,
                components=row.components,
            )
        except WhatsAppAPIError as exc:
            # Meta's own words, so the author knows what to change.
            raise TemplateError(
                f"Meta refused the template: {exc.message}",
                status_code=409 if exc.code in (100, 368) else 502,
            )

        row.meta_template_id = (response or {}).get("id") or row.meta_template_id
        row.status = (response or {}).get("status") or "PENDING"
        row.rejection_reason = None
        row.submitted_at = datetime.now(timezone.utc)
        row.last_synced_at = datetime.now(timezone.utc)
        self.db.commit()
        self.db.refresh(row)
        return row

    async def sync(self, tenant_id: int) -> Dict[str, Any]:
        """
        Read this workspace's templates back from Meta.

        Matches on name and language, which is how Meta identifies a template
        within a business account. Rows Meta no longer knows about are left
        alone rather than deleted: a template disappearing from the listing is
        not the same as the workspace wanting it gone.
        """
        waba_id, access_token = self._waba_credentials(tenant_id)

        try:
            remote = await self.client.list_templates(
                waba_id=waba_id, access_token=access_token
            )
        except WhatsAppAPIError as exc:
            raise TemplateError(f"Meta could not list the templates: {exc.message}", status_code=502)

        by_key = {
            (item.get("name"), item.get("language")): item
            for item in (remote or {}).get("data", [])
            if item.get("name")
        }

        updated, checked = 0, 0
        for row in self.list(tenant_id):
            checked += 1
            item = by_key.get((row.name, row.language))
            if item is None:
                continue
            row.status = item.get("status") or row.status
            row.meta_template_id = item.get("id") or row.meta_template_id
            # Meta's field is `rejected_reason`; absent when the template is fine.
            row.rejection_reason = item.get("rejected_reason") or None
            row.last_synced_at = datetime.now(timezone.utc)
            updated += 1

        self.db.commit()
        return {"checked": checked, "updated": updated}

    # --- internals ---------------------------------------------------------

    def _waba_credentials(self, tenant_id: int):
        try:
            creds = whatsapp_credentials(self.db, tenant_id)
        except CredentialsNotConfigured as exc:
            raise TemplateNotConfigured(str(exc))

        tenant = self.db.query(Tenant).filter(Tenant.id == tenant_id).first()
        waba_id = (tenant.wa_business_account_id or "").strip() if tenant else ""
        if not waba_id:
            raise TemplateNotConfigured(
                "This workspace has no WhatsApp Business Account id, so templates "
                "cannot be submitted. Set wa_business_account_id in workspace settings."
            )
        if not waba_id.isdigit():
            # The id goes into a URL path. A value with a slash or a dot segment
            # in it would point the request somewhere else in the Graph API,
            # carrying this workspace's token with it. Meta's ids are numeric.
            raise TemplateNotConfigured(
                "The WhatsApp Business Account id is the numeric id Meta shows in "
                "the app dashboard; this one is not a number."
            )
        return waba_id, creds.access_token
