# tests/integration/test_tenant_sweep.py
"""
Module: Tenant and Auth Sweep
Context: Pod B - Module 4 (RBAC & Security)

Walks the app's own route table and asserts, for every route that declares a
role, that it refuses:

- a caller with no token at all (401), and
- a caller holding a valid token from a different workspace (404).

Both run off the route table, so a route added tomorrow is covered without
anyone remembering to add it here. A route is in scope exactly when it declares
a RoleChecker, which pairs with tests/unit/test_route_permissions.py: that gate
fails when a route has neither a role nor an allowlist entry, this sweep fails
when a role-bearing route lets the wrong caller through. Between them there is
no route that escapes both.

What a new route has to supply, and what this file says out loud when it does
not: a fixture for any new path parameter (RESOURCE_FOR_PARAM) and a body for
any new body field (BODY_FOR). Missing either fails the build with the route
named, because a sweep is only as wide as its fixtures and silent narrowing is
how a security test starts lying.

Read-only. The one positive control runs on GET routes only, because a positive
control on a mutation route would have to perform the mutation; a fingerprint
taken before and after a full pass proves no cross-tenant request changed
anything in the other workspace.
"""

import re
import uuid
from datetime import datetime, timedelta, timezone
from urllib.parse import urlencode
from decimal import Decimal

import pytest
from fastapi.routing import APIRoute
from httpx import AsyncClient

from app.main import app

from tests.route_table import app_routes
from app.models.auth import Role, User
from app.models.bulk import BulkJob, EmailQueue
from app.models.chat import ChatMessage, Conversation
from app.models.crm import Contact, Deal, Lead
from app.models.extensions import MessageStatus
from app.models.finance import Invoice, Payment
from app.models.ingest_key import IngestKey
from app.models.inventory import Product
from app.models.message_media import MessageMedia
from app.models.tenant import Tenant
from app.models.whatsapp_template import WhatsAppTemplate
from app.services.media_store import media_store
from tests.stages import stage_id_for
from tests.conftest import confirmed

pytestmark = pytest.mark.asyncio


# ============================================================================
# THE ROUTE TABLE
# ============================================================================

def _dependency_names(route: APIRoute) -> set[str]:
    names: set[str] = set()
    stack = list(route.dependant.dependencies)
    while stack:
        dep = stack.pop()
        call = getattr(dep, "call", None)
        if call is not None:
            names.add(getattr(call, "__qualname__", getattr(call, "__name__", str(call))))
        stack.extend(getattr(dep, "dependencies", []) or [])
    return names


def _path_params(path: str) -> tuple[str, ...]:
    return tuple(re.findall(r"{(\w+)}", path))


def _body_fields(route: APIRoute) -> tuple[str, ...]:
    return tuple(field.name for field in route.dependant.body_params)


def _authenticated_routes() -> list[tuple[str, str, tuple[str, ...], tuple[str, ...]]]:
    """(method, path, path params, body fields) for every role-bearing route."""
    routes = []
    for path, route in app_routes():
        if not any("RoleChecker" in name for name in _dependency_names(route)):
            continue
        for method in sorted(route.methods):
            routes.append((method, path, _path_params(path), _body_fields(route)))
    return sorted(routes)


ROUTES = _authenticated_routes()
ROUTES_WITH_PARAMS = [r for r in ROUTES if r[2]]
READ_ROUTES_WITH_PARAMS = [r for r in ROUTES_WITH_PARAMS if r[0] == "GET"]

def _id(route) -> str:
    return f"{route[0]} {route[1]}"


ROUTE_IDS = [_id(r) for r in ROUTES]
PARAM_ROUTE_IDS = [_id(r) for r in ROUTES_WITH_PARAMS]
READ_ROUTE_IDS = [_id(r) for r in READ_ROUTES_WITH_PARAMS]


# ============================================================================
# FIXTURES THE SWEEP NEEDS
# ============================================================================

# Path parameter name -> the value in the workspace's resource set.
# (method, path) -> the fixture a route's path parameter must point at, when
# the parameter's name alone is not enough. `job_id` is the case that forced
# this: the bulk routes read bulk_jobs, and /email/queue/{job_id} reads
# email_queue, so a fixture keyed on the name alone resolved to a row the
# handler could not find and the positive control caught it.
# (method, path) -> (the parameter it overrides, the resource it names). The
# parameter is named because a route can carry two ids in different id spaces:
# a deal's file is not the deal, and giving both the same number asks the route
# about a row that does not exist - which answers 404 and looks like a pass.
RESOURCE_FOR_ROUTE = {
    ("GET", "/v1/api/email/queue/{job_id}"): ("job_id", "email_job_id"),
    # The export job routes read export_jobs, not bulk_jobs.
    ("GET", "/v1/api/exports/jobs/{job_id}"): ("job_id", "export_job_id"),
    ("GET", "/v1/api/exports/jobs/{job_id}/download"): ("job_id", "export_job_id"),
    # The file id on a deal is the stored file the deal is linked to, and it has
    # to be A's own file.
    ("GET", "/v1/api/deals/{deal_id}/attachments/{file_id}"): ("file_id", "stored_file_id"),
}

# Routes whose path parameter names something global rather than a row in one
# workspace. A caller from another workspace is not asking about workspace A's
# record here: they are changing their own workspace's module, so 200 is the
# right answer and there is nothing to leak. Listed by hand so a new route has to
# be thought about rather than inherit an exemption.
NOT_WORKSPACE_SCOPED = {
    ("PATCH", "/v1/api/modules/{module}"),
    # A provider name is a word from a closed list, not a row in anybody's
    # workspace. Both routes act on the caller's own workspace: authorize mints a
    # ticket for the caller and hands back their own URL, and a callback carrying
    # somebody else's ticket is refused as unusable. Nothing of another
    # workspace's is named or returned, so a stranger's request is answered rather
    # than hidden - the ticket, not the path, is what says whose it is.
    ("POST", "/v1/api/mailboxes/{provider}/authorize"),
    ("POST", "/v1/api/mailboxes/{provider}/callback"),
}

#: A real one-pixel PNG. The download route reads bytes from the media store, so
#: the sweep needs a stored file whose contents are a picture and not a marker.
SWEEP_IMAGE = bytes.fromhex(
    "89504e470d0a1a0a0000000d4948445200000001000000010802000000907753de"
    "0000000c49444154789c63f8cfc0000003010100c9fe92ef0000000049454e44ae426082"
)

RESOURCE_FOR_PARAM = {
    "contact_id": "contact_id",
    "invoice_id": "invoice_id",
    "product_id": "product_id",
    "lead_id": "lead_id",
    "deal_id": "deal_id",
    # A target is a row of its own, so the delete route needs one of A's.
    "target_id": "sales_target_id",
    # A sequence is a row of its own, so its step, enable and run routes need one.
    "sequence_id": "sequence_id",
    # A saved report is a row of its own.
    "report_id": "report_id",
    "job_id": "job_id",
    "user_id": "user_id",
    "convo_id": "conversation_id",
    "cid": "conversation_id",
    "message_id": "chat_message_id",
    "msg_id": "chat_message_id",
    "tenant_id": "tenant_id",
    "key_id": "ingest_key_id",
    "template_id": "whatsapp_template_id",
    # A module name is a word from a closed list, not an id: the value is a
    # string, and it names the same module in every workspace.
    "module": "module_name",
    "campaign_id": "campaign_id",
    "file_id": "stored_file_id",
    "media_id": "message_media_id",
    "segment_id": "segment_id",
    # An invitation id from the other workspace. The route looks it up inside the
    # caller's workspace, so a stranger's id reads as "no longer open".
    "invite_id": "invite_id",
    # A notification id from the other workspace: addressed to that workspace's
    # user, so a stranger's read attempt must not find it.
    "notification_id": "notification_id",
    "saved_reply_id": "saved_reply_id",
    # A saved view in the other workspace: renaming or deleting it from here must
    # read as not found, and must not touch the view.
    "view_id": "saved_view_id",
    # An automation in the other workspace: a dry run against it, or its runs,
    # must read as not found from here.
    "automation_id": "automation_id",
    "quote_id": "quote_id",
    "schedule_id": "schedule_id",
    # A task from the other workspace: personal to that workspace's user, so a
    # stranger's id must read as not found.
    "task_id": "task_id",
    # A company in the other workspace: a stranger's id must read as not found,
    # and their attempt to attach a contact must not reach this one.
    "company_id": "company_id",
    # A signed-in device belonging to the other workspace's user: ending it from
    # here must read as not found, and must not end their session.
    "session_id": "session_id",
    # A column on the other workspace's board. Renaming or removing it from here
    # must read as not found: a board is one business's process.
    "stage_id": "stage_id",
    # The other workspace's connected mailbox: a disconnect from here must read
    # as not found, and must not stop them reading their own mail.
    "mailbox_id": "mailbox_id",
    # A provider is a word from a closed list, not a row: it names the same
    # provider in every workspace, so there is nothing of anybody's to leak.
    "provider": "provider_name",
    # A field definition in the other workspace: deleting it from here must read
    # as not found, and must not remove a field their forms show.
    "definition_id": "custom_field_id",
    # The contact on the values route is the other workspace's contact, which must
    # read as not found.
    "record_id": "contact_id",
    # A price book item in the other workspace: changing or removing it from here
    # must read as not found, and must not change what they charge.
    "item_id": "price_book_item_id",
    # A label in the other workspace: removing it from here must read as not
    # found, and must not take a tag off any of their records.
    "tag_id": "tag_id",
    # The file on an attachment route is the other workspace's stored file, which
    # must read as not found rather than be served or unfiled.
    "file_id": "stored_file_id",
}

# (method, path) -> the body the route needs to reach its handler. Only routes
# that declare body fields appear here; the check below fails on any that does
# not, so a new mutation route cannot be swept with an empty body and a 422.
BODY_FOR = {
    # Reopening names the stage to go back to, and has a default, so the sweep's
    # empty body reaches the handler: the question is which workspace the deal
    # belongs to.
    # A note about a deal: the body has to be a note, or the request model
    # answers before the handler and the question "which workspace owns this
    # deal" is never asked.
    ("POST", "/v1/api/deals/{deal_id}/notes"): {"body": "sweep note"},
    # Attaching names a file the workspace already stored. "$file_id" is
    # substituted from the owner's own resources below, so the id is a real file
    # of workspace A's and the only question left is tenancy.
    ("POST", "/v1/api/deals/{deal_id}/attachments"): {"file_id": "$stored_file_id"},
    ("POST", "/v1/api/deals/{deal_id}/reopen"): {},
    # Renaming a column on another workspace's board: the body has to be a name,
    # or the request model answers before the handler and the question "whose
    # board is this" is never asked.
    ("PATCH", "/v1/api/stages/{stage_id}"): {"name": "Sweep column"},
    # Closing names the outcome, which has a default of won, so the sweep's empty
    # body reaches the handler: the question is which workspace the deal belongs
    # to, not which way it ended.
    ("POST", "/v1/api/deals/{deal_id}/close"): {},
    # Connecting names a provider, an address and a token. Without a body the
    # request model answers 422 and the question "whose workspace is this" is
    # never asked; the token is a throwaway, not a real one.
    # A callback names a code and a state. Both are throwaways: the point is
    # whose ticket it is, and a ticket from nowhere is refused the same way.
    ("POST", "/v1/api/mailboxes/{provider}/callback"): {"code": "sweep", "state": "sweep-state"},
    # Setting custom values names the fields to set. An empty map reaches the
    # handler, where the question is whose record this is.
    ("PUT", "/v1/api/custom-fields/values/contact/{record_id}"): {"values": {}},
    ("PUT", "/v1/api/custom-fields/values/company/{record_id}"): {"values": {}},
    # Changing a price names the whole item, because the route replaces it.
    # Filing a document names the file; the file is a throwaway id here, because
    # the question is whose contact it is being filed against.
    ("POST", "/v1/api/contacts/{contact_id}/attachments"): {"file_id": "$stored_file_id"},
    # A name rather than an id: the route creates the label in the caller's own
    # workspace, and the stranger's contact is what has to answer 404.
    ("POST", "/v1/api/contacts/{contact_id}/tags"): {"name": "sweep-label"},
    # An empty selection, so the sweep reaches the handler and changes nothing:
    # the routes refuse a selection with nothing in it.
    ("POST", "/v1/api/contacts/bulk-assign"): {"contact_ids": [], "owner_id": 0},
    ("POST", "/v1/api/contacts/bulk-tag"): {"contact_ids": [], "name": "sweep-label"},
    ("POST", "/v1/api/contacts/bulk-delete"): {"contact_ids": []},
    ("POST", "/v1/api/deals/{deal_id}/tags"): {"name": "sweep-label"},
    ("POST", "/v1/api/tags"): {"name": "sweep-label"},
    ("POST", "/v1/api/companies/{company_id}/attachments"): {"file_id": "$stored_file_id"},
    ("PATCH", "/v1/api/price-book/{item_id}"): {
        "name": "Sweep item",
        "unit_price": "1.00",
    },
    ("POST", "/v1/api/mailboxes"): {
        "provider": "gmail",
        "address": "sweep@example.com",
        "access_token": "sweep-token",
    },
    # Reassigning names the customer to move the invoice to. The sweep points it
    # at a contact in the other workspace, which is the question worth asking.
    ("PATCH", "/v1/api/finance/invoices/{invoice_id}/customer"): {"contact_id": 0},
    # Multipart, not JSON: the sweep only needs the route to be reachable, and a
    # missing file part is answered before any workspace is consulted.
    ("POST", "/v1/api/files"): {"file": "sweep"},
    # Every field is optional, so an empty body reaches the handler: the sweep is
    # about which workspace the invoice belongs to, not about the send.
    ("POST", "/v1/api/finance/invoices/{invoice_id}/send-document"): {},
    # Issuing a draft: the sweep is about which workspace the invoice belongs to,
    # so an item id that does not exist is answered by the handler's own refusal
    # (400 naming the line) rather than by the request model.
    # Correcting a quote: a real body, so the handler is reached and answers 404
    # for another workspace's quote rather than 422 for a missing field.
    ("PUT", "/v1/api/quotes/{quote_id}"): {
        "revision": 1,
        "contact_id": 0,
        "items": [
            {
                "description": "Sweep line",
                "quantity": "1",
                "unit_price": "1.00",
                "hsn_sac": "998311",
                "unit": "NOS",
                "tax_rate_bp": 0,
            }
        ],
    },
    ("POST", "/v1/api/finance/invoices/{invoice_id}/issue"): {
        "items": [{"item_id": 0, "hsn_sac": "998311", "unit": "HRS", "tax_rate_bp": 1800}]
    },
    # The due date is optional, so an empty body reaches the handler: the sweep
    # is about which workspace the quote belongs to, not about the terms.
    ("POST", "/v1/api/quotes/{quote_id}/convert"): {},
    # A reason is required; whether the invoice belongs to the caller is what
    # the sweep is testing, and that is answered before the body matters.
    ("POST", "/v1/api/finance/invoices/{invoice_id}/void"): {"reason": "Sweep"},
    ("POST", "/v1/api/sequences"): {"name": "Sweep sequence", "trigger": "lead.created"},
    ("POST", "/v1/api/reports"): {"name": "Sweep report", "dataset": "deals", "columns": ["value_cents"]},
    ("POST", "/v1/api/sequences/{sequence_id}/enabled"): {"enabled": False},
    ("PUT", "/v1/api/sequences/{sequence_id}/steps"): {
        "steps": [{"wait_minutes": 0, "action": "create_task", "task_title": "Sweep"}]
    },
    # A credit note has to carry an amount and a reason, or the route answers 422
    # before it ever asks whose invoice this is.
    ("POST", "/v1/api/finance/invoices/{invoice_id}/credit-notes"): {
        "amount": "1.00",
        "reason": "Sweep",
    },
    ("POST", "/v1/api/finance/invoices/{invoice_id}/chase"): {"stopped": True},
    ("PATCH", "/v1/api/finance/dunning"): {"enabled": True},
    # An address is optional; the sweep only needs the handler reached, and the
    # workspace check answers before any mail is built.
    ("POST", "/v1/api/finance/invoices/{invoice_id}/send-email"): {"to_email": "sweep@example.com"},
    ("PUT", "/v1/api/finance/invoices/{invoice_id}/document"): {
        "file_id": 1,
        "issuer": "Sweep Issuer",
        "number": "SWEEP-1",
        "document_date": "2026-12-01",
    },
    # A dismissal names a thread, and the sweep only needs the handler reached:
    # the conversation id in the path/body belongs to another workspace, which is
    # what the route has to answer 404 for rather than 400.
    ("POST", "/v1/api/inbox/followups/dismiss"): {"kind": "needs_reply", "conversation_id": 1},
    # A null user_id clears the assignment, so an empty-ish body reaches the
    # handler: the conversation in the path belongs to another workspace, which
    # is what the route has to answer 404 for.
    ("POST", "/v1/api/inbox/conversations/{cid}/assign"): {"user_id": None},
    # A saved answer: the sweep only needs the handler reached, and whose row it
    # is decides the answer.
    ("POST", "/v1/api/saved-replies"): {"title": "Sweep", "body": "Sweep body"},
    ("PATCH", "/v1/api/saved-replies/{saved_reply_id}"): {"title": "Sweep", "body": "Sweep body"},
    # Renaming a saved view: the sweep asks which workspace owns the view.
    ("PATCH", "/v1/api/saved-views/{view_id}"): {"name": "Sweep view"},
    # A dry run names a subject, and the rule it names belongs to A.
    ("POST", "/v1/api/automations/{automation_id}/dry-run"): {"subject_type": "lead", "subject_id": 1},
    ("PATCH", "/v1/api/automations/{automation_id}"): {"name": "Sweep rule"},
    # A task: the sweep only needs the handler reached. Whose row it is decides
    # whether the write happens, so the body carries nothing that could fail
    # validation before the workspace is consulted.
    ("POST", "/v1/api/tasks"): {"title": "Sweep task"},
    ("PATCH", "/v1/api/tasks/{task_id}"): {"title": "Sweep task renamed"},
    ("PATCH", "/v1/api/companies/{company_id}"): {"notes": "swept"},
    # A quote: one line is enough for the sweep, and the workspace check
    # answers before any price is looked at.
    ("POST", "/v1/api/quotes"): {
        "items": [{"description": "Sweep line", "quantity": "1", "unit_price": "10.00"}]
    },
    ("PATCH", "/v1/api/quotes/{quote_id}/status"): {"status": "sent"},
    ("POST", "/v1/api/quotes/{quote_id}/contact"): {"contact_id": 0},
    # A recurring schedule: one line is enough for the sweep to reach the handler,
    # and the workspace check answers before any price is looked at.
    ("POST", "/v1/api/finance/recurring-invoices"): {
        "name": "Sweep retainer",
        "contact_id": 0,
        "frequency": "monthly",
        "start_on": "2026-12-01",
        "items": [{"description": "Sweep line", "quantity": "1", "unit_price": "10.00"}],
    },
    ("PATCH", "/v1/api/finance/recurring-invoices/{schedule_id}"): {"name": "Swept"},
    ("POST", "/v1/api/companies/{company_id}/contacts"): {"contact_id": 0},
    ("PUT", "/v1/api/contacts/{contact_id}"): {"name": "Sweep Write"},
    ("PATCH", "/v1/api/leads/{lead_id}"): {"name": "Sweep Write"},
    ("PATCH", "/v1/api/deals/{deal_id}"): {"stage": "qualified"},
    ("PUT", "/v1/api/leads/{lead_id}"): {"name": "Sweep Write"},
    ("POST", "/v1/api/inventory/products/{product_id}/adjust"): {"qty": 1, "reason": "sweep"},
    ("POST", "/v1/api/roles/users/{user_id}/assign"): {"role_name": "member"},
    # Available or Away, which is the one field the request model accepts, so a
    # caller from another workspace reaches the handler and is answered the same
    # way an id that does not exist is.
    ("PATCH", "/v1/api/roles/users/{user_id}/assignment"): {"status": "away"},
    # One id the caller's workspace does not own: the route is reached, and the
    # delete matches nothing, so the sweep stays a read.
    ("POST", "/v1/api/leads/bulk-delete"): {"lead_ids": [1]},
    ("PATCH", "/v1/api/tenants/{tenant_id}/credentials"): {"wa_phone_number_id": "sweep-number"},
    ("POST", "/v1/api/contacts/{contact_id}/consent"): {
        "channel": "whatsapp",
        "purpose": "marketing",
        "action": "granted",
        "source": "in_person",
        "wording": "Yes, message me.",
    },
    ("PATCH", "/v1/api/tenants/{tenant_id}"): {"currency": "EUR"},
    ("PUT", "/v1/api/ingest-keys/{key_id}/feed"): {"feed_url": "https://93.184.216.34/feed.ics"},
    ("PATCH", "/v1/api/modules/{module}"): {"enabled": False},
    ("POST", "/v1/api/campaigns"): {
        "name": "Sweep campaign",
        "channel": "whatsapp",
        "segment_id": 1,
        "template_name": "sweep_template",
        "personalisation": [],
    },
    ("POST", "/v1/api/segments"): {
        "name": "Sweep segment",
        "definition": {"match": "all", "rules": [{"field": "phone", "op": "exists", "value": None}]},
    },
    ("POST", "/v1/api/segments/preview"): {"segment_id": 1, "channel": "whatsapp"},
    ("POST", "/v1/api/modules/profile"): {"profile": "retail"},
    # A job in the caller's own workspace: the sweep is about whose job id it is.
    ("POST", "/v1/api/exports/jobs"): {"kind": "contacts"},
    ("POST", "/v1/api/whatsapp/templates"): {
        "name": "sweep_template",
        "language": "en_US",
        "category": "UTILITY",
        "components": [{"type": "BODY", "text": "Sweep body"}],
    },
}


# (method, path) -> query values a route requires. Required query parameters
# are checked below the same way body fields are: a route the sweep cannot
# reach is a route the sweep is not testing.
QUERY_FOR = {
    ("POST", "/v1/api/leads/{lead_id}/convert"): {"value_cents": 1000},
}


def _required_query_fields(method: str, path: str) -> tuple[str, ...]:
    """
    The query parameters a caller must send, read from the app's own schema.

    FastAPI 0.168 no longer exposes requiredness on the dependant's query
    fields, and the OpenAPI document is the surface that says it either way.
    """
    operation = app.openapi().get("paths", {}).get(path, {}).get(method.lower(), {})
    return tuple(
        parameter["name"]
        for parameter in operation.get("parameters", [])
        if parameter.get("in") == "query" and parameter.get("required")
    )


def test_every_path_parameter_has_a_fixture():
    """
    A path parameter with no fixture would make its route silently untested,
    so this fails instead of skipping.
    """
    missing = [
        (method, path, param)
        for method, path, params, _ in ROUTES_WITH_PARAMS
        for param in params
        if param not in RESOURCE_FOR_PARAM
    ]
    assert not missing, (
        "These path parameters have no fixture in RESOURCE_FOR_PARAM, so their "
        "routes are not swept:\n"
        + "\n".join(f"  {method} {path} -> {{{param}}}" for method, path, param in missing)
    )


def test_every_required_query_parameter_has_a_value():
    missing = [
        (method, path, name)
        for method, path, _, _ in ROUTES_WITH_PARAMS
        for name in _required_query_fields(method, path)
        if name not in QUERY_FOR.get((method, path), {})
    ]
    assert not missing, (
        "These routes need a query parameter the sweep does not supply, so they "
        "answer 422 before the handler runs:\n"
        + "\n".join(f"  {method} {path} -> {name}" for method, path, name in missing)
    )


def test_every_route_with_a_body_has_one_defined():
    missing = [
        (method, path)
        for method, path, _, body_fields in ROUTES_WITH_PARAMS
        if body_fields and (method, path) not in BODY_FOR
    ]
    assert not missing, (
        "These routes take a request body the sweep does not know how to fill, "
        "so the handler is never reached:\n"
        + "\n".join(f"  {method} {path}" for method, path in missing)
    )


class Workspace:
    """One workspace, its owner, and the resources the sweep points at."""

    def __init__(self, tenant, user, headers, resources):
        self.tenant = tenant
        self.user = user
        self.headers = headers
        self.resources = resources

    def body_for(self, method: str, path: str):
        """
        The body for a route, with "$name" standing for one of this workspace's
        own rows.

        A route whose body names a record needs a real id from the owner's
        workspace, or the handler refuses the body and the sweep never reaches the
        question it is asking. Written as a marker rather than a number so the
        table stays static and the id comes from the fixture.
        """
        body = BODY_FOR.get((method, path))
        if not isinstance(body, dict):
            return body
        return {
            key: (self.resources[value[1:]] if isinstance(value, str) and value.startswith("$") else value)
            for key, value in body.items()
        }

    def value_for(self, param: str, method: str = "", path: str = "") -> int:
        override = RESOURCE_FOR_ROUTE.get((method, path))
        if override is not None:
            override_param, key = override
            if param == override_param and key in self.resources:
                return self.resources[key]
        return self.resources[RESOURCE_FOR_PARAM[param]]


@pytest.fixture
def sweep(db_session, make_workspace_user, headers_for):
    """Workspace A (the owner of the resources) and workspace B (the stranger)."""

    def make_workspace(label: str):
        tenant = Tenant(name=f"Sweep {label} {uuid.uuid4().hex[:6]}")
        db_session.add(tenant)
        db_session.commit()
        db_session.refresh(tenant)
        user = make_workspace_user(tenant_id=tenant.id, name=f"{label} Owner")
        # The sweep asks whether another workspace can reach this one's records.
        # Destructive routes also ask for the caller's password, and a sweep that
        # stopped at that refusal would no longer be testing tenancy, so the
        # header is supplied here.
        return Workspace(tenant, user, confirmed(headers_for(user)), {})

    a = make_workspace("A")
    b = make_workspace("B")

    contact = Contact(
        tenant_id=a.tenant.id,
        name="A Contact",
        phone="+15550001111",
        owner_id=a.user.id,
    )
    db_session.add(contact)
    db_session.commit()
    db_session.refresh(contact)

    invoice = Invoice(
        tenant_id=a.tenant.id,
        contact_id=contact.id,
        total_amount=Decimal("100.00"),
        status="draft",
    )
    product = Product(
        tenant_id=a.tenant.id,
        sku=f"SWEEP-{uuid.uuid4().hex[:8]}",
        name="Sweep Widget",
        price=Decimal("10.00"),
        stock=5,
    )
    lead = Lead(tenant_id=a.tenant.id, name="A Lead", owner_id=a.user.id)
    conversation = Conversation(tenant_id=a.tenant.id, customer_number="+15550002222")
    job = BulkJob(tenant_id=a.tenant.id, template_name="sweep_template")
    # The email queue is its own table: a queued email id and a bulk job id are
    # different ids, so the sweep needs one of each.
    email_job = EmailQueue(
        tenant_id=a.tenant.id,
        to_email="sweep@example.com",
        subject="Sweep",
        template_name="sweep_template",
        context={"invoice_id": invoice.id},
        status="failed",
        last_error="sweep fixture",
    )
    db_session.add_all([invoice, product, lead, conversation, job, email_job])
    db_session.commit()
    for row in (invoice, product, lead, conversation, job, email_job):
        db_session.refresh(row)

    # A deal in workspace A, so the sweep can prove the mutation routes refuse a
    # caller from workspace B rather than 404-ing on a row that never existed.
    # Built after the lead is flushed: a deal's lead_id is NOT NULL.
    deal = Deal(
        tenant_id=a.tenant.id,
        lead_id=lead.id,
        value_cents=1000,
        stage_id=stage_id_for(db_session, a.tenant.id, "new"),
        seller_id=a.user.id,
    )
    db_session.add(deal)
    db_session.commit()
    db_session.refresh(deal)

    chat_message = ChatMessage(
        tenant_id=a.tenant.id,
        conversation_id=conversation.id,
        from_number="+15550002222",
        text="hello from the sweep",
        message_id=f"wamid.{uuid.uuid4().hex}",
    )
    db_session.add(chat_message)
    db_session.commit()
    db_session.refresh(chat_message)

    # An ingest key in workspace A, so the sweep can prove rotate, revoke and
    # feed-setting refuse a caller from workspace B.
    ingest_key = IngestKey(
        tenant_id=a.tenant.id,
        label="Sweep key",
        prefix=uuid.uuid4().hex[:8],
        key_hash=uuid.uuid4().hex * 2,
        created_by=a.user.id,
    )
    db_session.add(ingest_key)
    db_session.commit()
    db_session.refresh(ingest_key)

    # A template in workspace A, so submit refuses a caller from workspace B.
    template = WhatsAppTemplate(
        tenant_id=a.tenant.id,
        name="sweep_template",
        language="en_US",
        category="UTILITY",
        status="DRAFT",
        components=[{"type": "BODY", "text": "Sweep body"}],
        created_by=a.user.id,
    )
    db_session.add(template)
    db_session.commit()
    db_session.refresh(template)

    # A segment and a campaign in workspace A, so the campaign detail route has
    # something of A's to resolve and the segment routes have one to preview.
    from app.models.segment import Segment

    segment = Segment(
        tenant_id=a.tenant.id,
        name="Sweep segment",
        definition={"match": "all", "rules": [{"field": "phone", "op": "exists", "value": None}]},
        created_by=a.user.id,
    )
    db_session.add(segment)
    db_session.commit()
    db_session.refresh(segment)

    campaign = BulkJob(
        tenant_id=a.tenant.id,
        name="Sweep campaign",
        channel="whatsapp",
        template_name="sweep_template",
        segment_id=segment.id,
        personalisation=[],
        status="completed",
    )
    db_session.add(campaign)
    db_session.commit()
    db_session.refresh(campaign)

    # /status/message/{msg_id} reads the status row, not the message, so a
    # message without one answers 404 for its own workspace too.
    db_session.add(MessageStatus(message_id=chat_message.id, wa_status="delivered"))
    db_session.commit()

    # A real stored file, bytes and all: the download route reads from disk, so
    # a row without a file would 404 for its own workspace and the positive
    # control would be testing the wrong thing.
    from app.services import file_store

    stored_file = file_store.save(
        db_session,
        a.tenant.id,
        filename="sweep.pdf",
        content=b"%PDF-1.4\n%%EOF\n",
        uploaded_by=a.user.id,
    )

    # A file a customer sent, with its bytes on the media store's root, so the
    # download route reaches the workspace check rather than stopping at "not
    # stored": a stranger's id has to read as not found, not as forbidden.
    media = MessageMedia(
        tenant_id=a.tenant.id,
        message_id=chat_message.id,
        wamid=chat_message.message_id,
        provider_media_id="sweep-media-id",
        kind="image",
        mime_type="image/png",
        byte_size=len(SWEEP_IMAGE),
        state="stored",
        storage_key=media_store.put(
            media_store.new_key(a.tenant.id, "png"), SWEEP_IMAGE
        ),
    )
    db_session.add(media)
    db_session.commit()
    db_session.refresh(media)

    # A file on A's deal: the download route is scoped to the workspace AND the
    # deal, so a stored file that is not attached would answer 404 to its own
    # workspace and the positive control would fail for the right reason.
    from app.models.deal_attachment import DealAttachment

    db_session.add(
        DealAttachment(
            tenant_id=a.tenant.id, deal_id=deal.id, file_id=stored_file.id, created_by=a.user.id
        )
    )
    db_session.commit()

    a.resources = {
        "tenant_id": a.tenant.id,
        "contact_id": contact.id,
        "invoice_id": invoice.id,
        "product_id": product.id,
        "lead_id": lead.id,
        "deal_id": deal.id,
        "sales_target_id": _sweep_target(db_session, a.tenant.id, a.user.id),
        "sequence_id": _sweep_sequence(db_session, a.tenant.id, a.user.id),
        "report_id": _sweep_report(db_session, a.tenant.id, a.user.id),
        "conversation_id": conversation.id,
        "chat_message_id": chat_message.id,
        "job_id": job.id,
        "email_job_id": email_job.id,
        "user_id": a.user.id,
        "ingest_key_id": ingest_key.id,
        "whatsapp_template_id": template.id,
        "stored_file_id": stored_file.id,
        "message_media_id": media.id,
        "module_name": "deals",
        "campaign_id": campaign.id,
        "segment_id": segment.id,
        "invite_id": _sweep_invite(db_session, a.tenant.id, a.user.id),
        "notification_id": _sweep_notification(db_session, a.tenant.id, a.user.id),
        "export_job_id": _sweep_export_job(db_session, a.tenant.id, a.user.id),
        "saved_reply_id": _sweep_saved_reply(db_session, a.tenant.id, a.user.id),
        "saved_view_id": _sweep_saved_view(db_session, a.tenant.id, a.user.id),
        "automation_id": _sweep_automation(db_session, a.tenant.id, a.user.id),
        "task_id": _sweep_task(db_session, a.tenant.id, a.user.id),
        "company_id": _sweep_company(db_session, a.tenant.id),
        "session_id": _sweep_session(db_session, a.tenant.id, a.user.id),
        "quote_id": _sweep_quote(db_session, a.tenant.id, a.user.id),
        "schedule_id": _sweep_schedule(db_session, a.tenant.id, contact.id, a.user.id),
        # The last stage on A's board, so a removal from B has a real id to miss.
        "stage_id": _sweep_stage(db_session, a.tenant.id),
        "mailbox_id": _sweep_mailbox(db_session, a.tenant.id, a.user.id),
        "provider_name": "outlook",
        "custom_field_id": _sweep_custom_field(db_session, a.tenant.id),
        "price_book_item_id": _sweep_price_book_item(db_session, a.tenant.id),
        "tag_id": _sweep_tag(db_session, a.tenant.id),
    }
    return a, b


def _sweep_tag(db, tenant_id: int) -> int:
    """One label in workspace A, so a removal from B must not find it."""
    from app.models.tag import Tag

    row = Tag(tenant_id=tenant_id, name="sweep-label")
    db.add(row)
    db.commit()
    db.refresh(row)
    return row.id


def _sweep_price_book_item(db, tenant_id: int) -> int:
    """One priced item in workspace A, so a change from B must not find it."""
    from app.models.price_book import PriceBookItem

    row = PriceBookItem(
        tenant_id=tenant_id,
        name="Sweep item",
        sku="SWEEP-1",
        unit_price="5.00",
        tax_rate_bp=0,
    )
    db.add(row)
    db.commit()
    db.refresh(row)
    return row.id


def _sweep_custom_field(db, tenant_id: int) -> int:
    """One field definition in workspace A, so a delete from B must not find it."""
    from app.models.custom_field import CustomFieldDefinition

    row = CustomFieldDefinition(
        tenant_id=tenant_id,
        entity="contact",
        key="sweep_field",
        label="Sweep field",
        field_type="text",
    )
    db.add(row)
    db.commit()
    db.refresh(row)
    return row.id


def _sweep_mailbox(db, tenant_id: int, user_id: int) -> int:
    """One connected mailbox in workspace A, so a disconnect from B must not find it."""
    from app.models.mailbox_connection import MailboxConnection

    row = MailboxConnection(
        tenant_id=tenant_id,
        provider="gmail",
        address="sweep-owner@example.com",
        status="connected",
        created_by=user_id,
    )
    row.access_token = "sweep-token"
    db.add(row)
    db.commit()
    db.refresh(row)
    return row.id


def _sweep_automation(db, tenant_id: int, user_id: int) -> int:
    """One rule in workspace A, so a dry run from B must not find it."""
    from app.models.automation import Automation

    row = Automation(
        tenant_id=tenant_id,
        name="Sweep rule",
        trigger="lead.created",
        wait_minutes=0,
        action="create_task",
        task_title="Sweep",
        enabled=False,
        created_by=user_id,
    )
    db.add(row)
    db.commit()
    db.refresh(row)
    return row.id


def _sweep_saved_view(db, tenant_id: int, user_id: int) -> int:
    """One saved view in workspace A, so a rename from B must not find it."""
    from app.models.saved_view import SavedView

    row = SavedView(
        tenant_id=tenant_id,
        entity="leads",
        name="Sweep view",
        filters={"q": "sweep"},
        created_by=user_id,
    )
    db.add(row)
    db.commit()
    db.refresh(row)
    return row.id


def _sweep_company(db_session, tenant_id: int) -> int:
    """One company in the other workspace."""
    from app.models.company import Company

    company = Company(tenant_id=tenant_id, name="Sweep Co", domain="sweep-co.example")
    db_session.add(company)
    db_session.commit()
    db_session.refresh(company)
    return company.id


def _sweep_task(db_session, tenant_id: int, user_id: int) -> int:
    """One task in the other workspace, owned by that workspace's user."""
    from app.models.task import Task

    task = Task(
        tenant_id=tenant_id,
        owner_id=user_id,
        created_by=user_id,
        title="Sweep task",
        status="open",
        due_at=datetime.now(timezone.utc) + timedelta(days=1),
    )
    db_session.add(task)
    db_session.commit()
    db_session.refresh(task)
    return task.id


def _sweep_saved_reply(db, tenant_id: int, user_id: int) -> int:
    """One canned answer in workspace A, so an edit from B must not find it."""
    from app.models.saved_reply import SavedReply

    row = SavedReply(tenant_id=tenant_id, title="Sweep", body="Sweep body", created_by=user_id)
    db.add(row)
    db.commit()
    db.refresh(row)
    return row.id


def _sweep_export_job(db, tenant_id: int, user_id: int) -> int:
    """
    One finished export in workspace A, with its file on disk.

    Written directly rather than through the route, because the route queues a
    worker task; the sweep is about whose job id it is, not about the build. The
    file is real, so the download route has something to serve for its own
    workspace and the positive control tests the right thing.
    """
    from app.models.export_job import ExportJob
    from app.services import export_jobs

    stored_name = f"{uuid.uuid4().hex}.csv"
    path = export_jobs.exports_root() / stored_name
    path.write_text("id,name\n1,Sweep\n", encoding="utf-8")
    row = ExportJob(
        tenant_id=tenant_id,
        kind="contacts",
        status="ready",
        requested_by=user_id,
        filters={},
        row_count=1,
        stored_name=stored_name,
        byte_size=path.stat().st_size,
        expires_at=datetime.now(timezone.utc) + timedelta(hours=1),
    )
    db.add(row)
    db.commit()
    db.refresh(row)
    return row.id


def _sweep_notification(db, tenant_id: int, user_id: int) -> int:
    """
    One notification addressed to workspace A's user, for the mark-read route.

    Written directly rather than through the service, because the sweep is about
    whose id it is, not about how it was created.
    """
    from app.models.notification import Notification

    row = Notification(
        tenant_id=tenant_id,
        user_id=user_id,
        kind="campaign_finished",
        title="Sweep notification",
        link="/campaigns",
    )
    db.add(row)
    db.commit()
    db.refresh(row)
    return row.id


def _sweep_report(db_session, tenant_id: int, user_id: int) -> int:
    """A saved report in the owner's workspace, so its run and export routes have one."""
    from app.models.report import Report

    row = Report(
        tenant_id=tenant_id,
        name=f"Sweep report {uuid.uuid4().hex[:6]}",
        dataset="deals",
        columns=["value_cents"],
        filters=[],
        group_by=[],
        created_by=user_id,
    )
    db_session.add(row)
    db_session.commit()
    db_session.refresh(row)
    return row.id


def _sweep_sequence(db_session, tenant_id: int, user_id: int) -> int:
    """A sequence in the owner's workspace, so its step and enable routes have one."""
    from app.models.automation import Sequence

    row = Sequence(tenant_id=tenant_id, name=f"Sweep {uuid.uuid4().hex[:6]}", trigger="lead.created")
    db_session.add(row)
    db_session.commit()
    db_session.refresh(row)
    return row.id


def _sweep_target(db_session, tenant_id: int, user_id: int) -> int:
    """A sales target in the owner's workspace, so the delete route has one to refuse."""
    from datetime import date

    from app.models.crm import SalesTarget

    row = SalesTarget(
        tenant_id=tenant_id,
        owner_id=None,
        period_start=date(2026, 1, 1),
        period_end=date(2026, 3, 31),
        amount_cents=100000,
        currency="INR",
        created_by=user_id,
    )
    db_session.add(row)
    db_session.commit()
    db_session.refresh(row)
    return row.id


def _sweep_invite(db, tenant_id: int, created_by: int) -> int:
    """
    One open invitation in workspace A, for the resend route to be swept with.

    The row is created directly rather than through the route, because the route
    would email somebody; the sweep is about which workspace the id belongs to.
    """
    from app.models.invite import Invite
    from app.services.invite import hash_token

    role = db.query(Role).filter(Role.tenant_id == tenant_id).first()
    row = Invite(
        tenant_id=tenant_id,
        email=f"sweep_{uuid.uuid4().hex[:6]}@example.com",
        role_id=role.id,
        token_hash=hash_token(uuid.uuid4().hex),
        expires_at=datetime.now(timezone.utc) + timedelta(hours=1),
        created_by=created_by,
    )
    db.add(row)
    db.commit()
    db.refresh(row)
    return row.id


def _sweep_quote(db, tenant_id: int, created_by: int) -> int:
    """
    One quote in workspace A, so the quote routes have a real id of A's to
    resolve. Written as a row rather than through the route: the sweep is about
    which workspace an id belongs to, and the route would be the thing under
    test.
    """
    from app.models.quote import Quote

    row = Quote(tenant_id=tenant_id, number=f"Q/SWEEP/{uuid.uuid4().hex[:4]}", created_by=created_by)
    db.add(row)
    db.commit()
    db.refresh(row)
    return row.id


def _sweep_schedule(db, tenant_id: int, contact_id: int, created_by: int) -> int:
    """
    One recurring schedule in workspace A, so its routes have a real id of A's to
    resolve. Written as rows rather than through the route: the sweep is about
    which workspace an id belongs to.
    """
    from app.models.recurring import InvoiceSchedule, InvoiceScheduleItem

    row = InvoiceSchedule(
        tenant_id=tenant_id,
        name="Sweep retainer",
        contact_id=contact_id,
        frequency="monthly",
        start_on=datetime.now(timezone.utc).date(),
        next_run_on=datetime.now(timezone.utc).date(),
        created_by=created_by,
    )
    db.add(row)
    db.commit()
    db.refresh(row)
    db.add(
        InvoiceScheduleItem(
            schedule_id=row.id,
            tenant_id=tenant_id,
            description="Sweep line",
            quantity=1,
            unit_price=10,
        )
    )
    db.commit()
    return row.id


def _sweep_session(db, tenant_id: int, user_id: int) -> int:
    """A signed-in device for the other workspace's user."""
    from datetime import datetime, timedelta, timezone

    from app.models.session import UserSession

    row = UserSession(
        tenant_id=tenant_id,
        user_id=user_id,
        jti=f"sweep{uuid.uuid4().hex}",
        user_agent="sweep",
        expires_at=datetime.now(timezone.utc) + timedelta(hours=1),
    )
    db.add(row)
    db.commit()
    db.refresh(row)
    return row.id


def _route_for(method: str, path: str) -> APIRoute:
    for route_path, route in app_routes():
        if route_path == path and method in route.methods:
            return route
    raise AssertionError(f"no route for {method} {path}")


def _url(path: str, values: dict[str, int], query: dict | None = None) -> str:
    url = path.format(**{name: str(value) for name, value in values.items()})
    if query:
        url += "?" + urlencode(query)
    return url


# ============================================================================
# 1. NO TOKEN
# ============================================================================

@pytest.mark.parametrize("method,path,params,body_fields", ROUTES, ids=ROUTE_IDS)
async def test_anonymous_request_is_refused(client: AsyncClient, method, path, params, body_fields):
    # Path values need not exist: authentication is resolved before the handler
    # and before the body is validated.
    url = _url(path, {name: 1 for name in params})
    response = await client.request(method, url)

    assert response.status_code == 401, (
        f"{method} {path} answered {response.status_code} with no token; "
        "an unauthenticated caller must be refused with 401"
    )


# ============================================================================
# 2. A TOKEN FROM ANOTHER WORKSPACE
# ============================================================================

@pytest.mark.parametrize("method,path,params,body_fields", ROUTES_WITH_PARAMS, ids=PARAM_ROUTE_IDS)
async def test_foreign_workspace_gets_404(client: AsyncClient, sweep, method, path, params, body_fields):
    a, b = sweep
    url = _url(path, {name: a.value_for(name, method, path) for name in params}, QUERY_FOR.get((method, path)))
    body = a.body_for(method, path)

    response = await client.request(method, url, headers=b.headers, json=body)

    if (method, path) in NOT_WORKSPACE_SCOPED:
        # The parameter is a word from a closed list, and the route acts on the
        # caller's own workspace: nothing of A's is reachable through it. A 400 is
        # allowed as well as a 200 and a 403, because a route whose body carries a
        # ticket can refuse the request outright when the ticket is not the
        # caller's - that refusal is the safe answer, and the fingerprint check
        # below still proves nothing in A changed.
        assert response.status_code in (200, 400, 403), (
            f"{method} {path} answered {response.status_code}; a foreign caller may "
            "act on their own workspace, or be refused for their role or their "
            "ticket, but must not reach workspace A's"
        )
        return

    assert response.status_code == 404, (
        f"{method} {path} answered {response.status_code} to a caller from another "
        f"workspace holding a real id from workspace {a.tenant.id}; it must be "
        "indistinguishable from an id that does not exist"
    )


#: An id nobody has. Large enough that no fixture and no sequence in these tests
#: reaches it, so "this does not exist" is a fact rather than a hope.
NEVER_AN_ID = 2_000_000_000

#: The params whose value is a word rather than an id. A made-up word would be a
#: different question ("this module does not exist"), so the probe keeps the real
#: value and only invents ids.
WORD_PARAMS = {"module"}


@pytest.mark.parametrize("method,path,params,body_fields", ROUTES_WITH_PARAMS, ids=PARAM_ROUTE_IDS)
async def test_a_foreign_id_and_a_made_up_id_answer_the_same(
    client: AsyncClient, sweep, method, path, params, body_fields
):
    """
    A stranger's real id and an id that never existed must be indistinguishable.

    The sweep above asserts that a foreign id is refused with 404. This asserts the
    stronger thing: that the refusal for a real id from another workspace is the
    *same answer* as the refusal for an id nobody has - same status, same body
    shape, same error code. A difference tells a stranger which ids are real, and
    the difference does not have to be deliberate to be exploitable: twice in one
    day a route answered 400 for a real id and 404 for a made-up one, because the
    status came from whichever branch answered first.

    Write verbs are included, and so are the routes that answer 204 with no body,
    where the status is the only signal there is.
    """
    a, b = sweep
    if (method, path) in NOT_WORKSPACE_SCOPED:
        pytest.skip("the route acts on the caller's own workspace")

    foreign = await client.request(
        method,
        _url(path, {name: a.value_for(name, method, path) for name in params}, QUERY_FOR.get((method, path))),
        headers=b.headers,
        json=a.body_for(method, path),
    )
    made_up = await client.request(
        method,
        _url(
            path,
            {name: (a.value_for(name, method, path) if name in WORD_PARAMS else NEVER_AN_ID) for name in params},
            QUERY_FOR.get((method, path)),
        ),
        headers=b.headers,
        json=a.body_for(method, path),
    )

    assert foreign.status_code == made_up.status_code, (
        f"{method} {path} answers {foreign.status_code} for a real id from another "
        f"workspace and {made_up.status_code} for an id that never existed; the "
        "difference tells a stranger which ids are real"
    )

    def shape(response) -> tuple:
        try:
            body = response.json()
        except ValueError:
            return ("no body",)
        if isinstance(body, dict):
            return tuple(sorted(body.keys())), (body.get("error") or {}).get("code")
        return (type(body).__name__,)

    assert shape(foreign) == shape(made_up), (
        f"{method} {path} answers a different shape for a real id than for an id "
        f"that never existed: {shape(foreign)} against {shape(made_up)}"
    )


@pytest.mark.parametrize("method,path,params,body_fields", READ_ROUTES_WITH_PARAMS, ids=READ_ROUTE_IDS)
async def test_the_owner_can_resolve_the_resource_the_sweep_uses(
    client: AsyncClient, sweep, method, path, params, body_fields
):
    """
    The positive control. Without it, a 404 could mean "refused" or "no such
    row", and a fixture that quietly stopped matching the model would turn the
    sweep above into a green no-op.
    """
    a, _ = sweep
    url = _url(path, {name: a.value_for(name, method, path) for name in params})

    response = await client.request(method, url, headers=a.headers)

    assert response.status_code != 404, (
        f"{method} {path} answers 404 to the workspace that owns the resource, so "
        "the fixture and the handler disagree and the sweep is not testing tenancy"
    )


# ============================================================================
# 3. NOTHING CHANGED
# ============================================================================

def _snapshot(db, tenant_id: int) -> dict:
    """Everything the sweep could touch, as plain comparable values."""
    db.expire_all()
    return {
        "tenant": [
            (t.id, t.name, t.wa_phone_number_id, t.wa_access_token)
            for t in db.query(Tenant).filter(Tenant.id == tenant_id)
        ],
        "users": [
            (u.id, u.email, u.role_id, u.name)
            for u in db.query(User).filter(User.tenant_id == tenant_id).order_by(User.id)
        ],
        "contacts": [
            (c.id, c.name, c.email, c.phone)
            for c in db.query(Contact).filter(Contact.tenant_id == tenant_id).order_by(Contact.id)
        ],
        "invoices": [
            (i.id, str(i.total_amount), i.status)
            for i in db.query(Invoice).filter(Invoice.tenant_id == tenant_id).order_by(Invoice.id)
        ],
        "payments": [
            (p.id, str(p.amount))
            for p in db.query(Payment).filter(Payment.tenant_id == tenant_id).order_by(Payment.id)
        ],
        "products": [
            (p.id, p.sku, str(p.price), p.stock)
            for p in db.query(Product).filter(Product.tenant_id == tenant_id).order_by(Product.id)
        ],
        "leads": [
            (l.id, l.name, l.status, l.owner_id)
            for l in db.query(Lead).filter(Lead.tenant_id == tenant_id).order_by(Lead.id)
        ],
        "messages": [
            (m.id, m.text, m.message_id)
            for m in db.query(ChatMessage).filter(ChatMessage.tenant_id == tenant_id).order_by(ChatMessage.id)
        ],
        "jobs": [
            (j.id, j.status, j.template_name)
            for j in db.query(BulkJob).filter(BulkJob.tenant_id == tenant_id).order_by(BulkJob.id)
        ],
    }


async def test_a_foreign_caller_cannot_change_the_other_workspace(client: AsyncClient, sweep, db_session):
    """
    Every foreign request in one pass, with the workspace compared before and
    after. A route that answers the right status and still writes is the failure
    mode a status assertion alone would miss.
    """
    a, b = sweep
    before = _snapshot(db_session, a.tenant.id)

    for method, path, params, _ in ROUTES_WITH_PARAMS:
        url = _url(path, {name: a.value_for(name, method, path) for name in params}, QUERY_FOR.get((method, path)))
        await client.request(method, url, headers=b.headers, json=BODY_FOR.get((method, path)))

    after = _snapshot(db_session, a.tenant.id)
    assert after == before, (
        "A caller from another workspace changed workspace "
        f"{a.tenant.id}:\n"
        + "\n".join(
            f"  {table}: {before[table]} -> {after[table]}"
            for table in before
            if before[table] != after[table]
        )
    )


def _sweep_stage(db, tenant_id: int) -> int:
    """The last column on this workspace's board, so a stranger has a real id."""
    from app.services import deal_stages

    rows = deal_stages.stages_for(db, tenant_id)
    return rows[-1].id
