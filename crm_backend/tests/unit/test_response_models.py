# tests/unit/test_response_models.py
"""
Every route answers with a schema, not with whatever a handler happened to build.

A route that returns a dict returns every key in it, so a column added to a
serialiser leaks by default and nobody has to decide anything. The audit asks
for the response model to be a schema so that a new column cannot leak without
someone adding it on purpose.

The allowlist below is the routes that answer something other than a JSON
document of records - a file, a page, a provider's ack - or a one-line
acknowledgement. Each entry carries its reason, and the test fails when the
real set differs from this one, so a new dict route is a decision rather than an
accident.
"""

from tests.route_table import app_routes

# (method, path) -> why this route has no response model.
ALLOWED_WITHOUT_SCHEMA = {
    ("POST", "/v1/api/auth/logout"): "204 with no body; there is nothing to type",
    # Deleting a sales target: 204 with no body, because the row it described is
    # gone. Nothing about the deleted target is returned, so nothing can leak.
    ("DELETE", "/v1/api/sales/targets/{target_id}"): "204, no body; the target is gone",
    ("GET", "/"): "root banner, one string",
    ("GET", "/metrics"): "prometheus text, not JSON",
    ("GET", "/ops/health"): "infrastructure probe",
    ("GET", "/ops/ready"): "infrastructure probe",
    ("GET", "/ops/limits"): "infrastructure probe",
    ("GET", "/v1/api/contacts/export"): "file download",
    ("GET", "/v1/api/files/{file_id}"): "file download",
    # A saved report as CSV: a file download, not JSON.
    ("GET", "/v1/api/reports/{report_id}/export"): "file download",
    ("DELETE", "/v1/api/reports/{report_id}"): "204, no body; the report is gone",
    ("GET", "/v1/api/deals/{deal_id}/attachments/{file_id}"): "file download",
    ("DELETE", "/v1/api/deals/{deal_id}/attachments/{file_id}"): "204, no body; the file stays in the store, only the link goes",
    # Unfiling a document from a contact or a company: the link goes and the
    # stored file stays, because another record may carry the same bytes.
    ("DELETE", "/v1/api/contacts/{contact_id}/attachments/{file_id}"): "204, no body; the file stays in the store, only the link goes",
    ("DELETE", "/v1/api/companies/{company_id}/attachments/{file_id}"): "204, no body; the file stays in the store, only the link goes",
    ("DELETE", "/v1/api/stages/{stage_id}"): "204, no body; removing a column says nothing about what is left",
    ("GET", "/v1/api/chat/media/{media_id}"): "the file a customer sent: image, voice note or download",
    ("GET", "/v1/api/leads/export"): "file download",
    ("GET", "/v1/api/deals/export"): "file download",
    ("GET", "/v1/api/finance/invoices/export"): "file download",
    ("GET", "/v1/api/exports/jobs/{job_id}/download"): "file download",
    ("GET", "/v1/api/unsubscribe/{token}"): "HTML page for a customer",
    ("GET", "/v1/api/pay/{token}"): "HTML page for a customer paying an invoice",
    # The customer's portal page: server-rendered HTML for somebody who is not a
    # user of the product, with no session and no JSON. Nothing here can leak a
    # column because nothing here is a schema.
    ("GET", "/v1/api/portal/{token}"): "HTML page for the customer, not JSON",
    ("POST", "/v1/api/pay/{token}/start"): "HTML page that opens the provider's checkout",
    ("POST", "/v1/api/pay/{token}/webhook"): "provider ack, always 200 unless the signature fails",
    ("POST", "/v1/api/unsubscribe/{token}"): "HTML page or a provider's one-click ack",
    ("GET", "/v1/api/webhooks/whatsapp"): "Meta's verification challenge",
    ("POST", "/v1/api/webhooks/whatsapp"): "provider ack, always 200",
    ("POST", "/v1/api/ingest/email"): "provider ack",
    ("POST", "/v1/api/ingest/calendar"): "provider ack",
    ("DELETE", "/v1/api/auth/users/{user_id}"): "one-line ack",
    ("DELETE", "/v1/api/contacts/{contact_id}"): "one-line ack",
    ("DELETE", "/v1/api/finance/invoices/{invoice_id}"): "204, no body; the draft is gone",
    ("DELETE", "/v1/api/quotes/{quote_id}"): "204, no body; the draft quote is gone",
    ("DELETE", "/v1/api/saved-views/{view_id}"): "204, no body; the view is gone and the records it pointed at are untouched",
    ("DELETE", "/v1/api/automations/{automation_id}"): "204, no body; the rule is gone and the runs it already made stay",
    # A label off a record, and a label out of the workspace: 204 and nothing to
    # type. Taking a label off does not touch the record, and removing the label
    # from the workspace does not touch the records that carried it.
    ("DELETE", "/v1/api/contacts/{contact_id}/tags/{tag_id}"): "204, no body; the record stays and loses one label",
    ("DELETE", "/v1/api/deals/{deal_id}/tags/{tag_id}"): "204, no body; the deal stays and loses one label",
    ("DELETE", "/v1/api/tags/{tag_id}"): "204, no body; the label goes and the records that carried it stay",
    ("DELETE", "/v1/api/deals/{deal_id}"): "one-line ack",
    ("DELETE", "/v1/api/messages/{message_id}"): "one-line ack",
    ("DELETE", "/v1/api/privacy/customers/{contact_id}"): "one-line ack",
    ("DELETE", "/v1/api/segments/{segment_id}"): "one-line ack",
    ("PUT", "/v1/api/auth/users/password"): "one-line ack",
    ("GET", "/v1/api/analytics/kpis"): "aggregate numbers only",
    ("GET", "/v1/api/analytics/avg-response"): "aggregate numbers only",
    ("GET", "/v1/api/analytics/sentiment"): "aggregate numbers only",
    ("GET", "/v1/api/status/summary"): "queue counters",
    ("GET", "/v1/api/status/message/{msg_id}"): "delivery status for one message",
    ("GET", "/v1/api/email/queue/{job_id}"): "queue row",
    ("POST", "/v1/api/email/send-email"): "one-line ack",
    ("POST", "/v1/api/whatsapp/send-text"): "provider id for one message",
    ("POST", "/v1/api/whatsapp/send-template"): "provider id for one message",
    ("POST", "/v1/api/auth/password-reset/confirm"): "204, no body",
    ("POST", "/v1/api/notifications/{notification_id}/read"): "204, no body",
    ("POST", "/v1/api/leads/bulk-import"): "import summary",
    ("POST", "/v1/api/leads/bulk-delete"): "delete summary",
    ("GET", "/v1/api/contacts/{contact_id}/consent"): "consent event list",
    ("POST", "/v1/api/contacts/{contact_id}/consent"): "consent event",
}


def _routes_without_schema():
    found = set()
    for path, route in app_routes():
        if getattr(route, "response_model", None) is not None:
            continue
        for method in route.methods:
            found.add((method, path))
    return found


def test_no_new_route_returns_an_untyped_dict():
    found = _routes_without_schema()
    new = sorted(found - set(ALLOWED_WITHOUT_SCHEMA))
    assert new == [], (
        "these routes answer with a bare dict, so a new column would leak by "
        "default: " + ", ".join(f"{m} {p}" for m, p in new)
    )


def test_the_allowlist_has_no_stale_entries():
    """A route that gained a schema should lose its exemption."""
    found = _routes_without_schema()
    stale = sorted(set(ALLOWED_WITHOUT_SCHEMA) - found)
    assert stale == [], (
        "these routes now declare a response model, so remove them from the "
        "allowlist: " + ", ".join(f"{m} {p}" for m, p in stale)
    )
