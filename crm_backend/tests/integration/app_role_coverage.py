"""Which integration files run under the row level security policy, and which do not.

Most of the suite runs the app on the owner connection, which is a superuser in
CI, so every policy is bypassed for the requests it makes. A file only tests the
policy when it serves the API over the product's role, which is what
``app_role_client`` in tests/conftest.py does, and it only means something when
the file also reads its own workspace's data as a control - otherwise an empty
database passes every isolation check.

Three things a file learns the moment it starts committing for real, all hidden
while every test shared one transaction and rolled back:

1. a fixed value in a mock or a test collides on the next run, or makes a .one()
   read find two rows (the document-send mock returned one "wamid.DOC1" for every
   test; a contacts test posted a fixed address and read it back with .one()).
   tests/unit/test_no_fixed_value_lands_in_a_unique_column.py now guards the
   globally unique columns in every converted file.
2. any real I/O the fixtures were quietly reaching for becomes a live call
   (saving an incoming message queued an AI task to a real broker, so the
   fixture has to request mock_celery_tasks by name).
3. reading a row back through the test session's identity map after the app
   changed or deleted it on its own connection raises rather than answering -
   ObjectDeletedError from .get(), DetachedInstanceError after expunge_all().
   Keep the id before the request, expunge, and ask a fresh SELECT. This is the
   same mistake as trusting a flushed-but-uncommitted row, seen from the other
   side, and it will keep appearing wherever a test reads back what the app did.

Expect all three in every file below that moves.

This list is the state of that conversion, and a test keeps it honest: a file
that starts using the fixture without appearing here fails, and a file listed
here that stops using it fails too. The next run starts from this list instead of
from memory.

CONVERTED is the money-and-trust order: where another workspace's row would do
damage first.
"""

#: file -> what its control read is. The control is the part that makes the file
#: count: the same request must return this workspace's own row before the test
#: asserts that another workspace's row is invisible.
CONVERTED = {
    "test_a_cross_workspace_read_through_the_app.py": (
        "the caller's own contact is listed and fetched before another "
        "workspace's contact is required to be absent, plus a direct app-role "
        "select of the other row"
    ),
    "test_export_needs_member.py": (
        "a member's own contact must appear in their export before another "
        "workspace's contact is required to be absent from it, and "
        "test_the_policy_is_on_while_the_export_is_served reads the other "
        "workspace's contacts directly as the app role and requires zero - the "
        "export assertion alone passes with the policy off, because the export "
        "query filters by tenant too"
    ),
    "test_a_pay_link_cannot_read_what_it_should_not.py": (
        "the public pay link runs on the identity session, which declares the "
        "cross-tenant bypass, so the token is the only thing in front of any "
        "invoice. Measured here rather than assumed: the signature is 32 hex "
        "characters (128 bits) and editing any of the four fields is refused; the "
        "bypass query asks for one invoice id in one workspace, both taken from "
        "the signed payload, and a correctly signed token naming another "
        "workspace's invoice finds nothing (404); a cancelled invoice says so and "
        "offers no button, and a paid one says so. It has NO expiry: a leaked "
        "link works until the signing secret is rotated, which invalidates every "
        "link in every workspace at once. That is the design in "
        "app/services/pay_link.py, not an oversight this file covers."
    ),
    "test_pay_provider.py": (
        "the pay page and the signed webhook run as the app role, with the "
        "identity session carrying the cross-tenant bypass the product declares, "
        "and test_the_policy_hides_another_workspaces_invoice_from_the_app_role "
        "reads another workspace's invoice on an ordinary session with a tenant "
        "set and requires zero"
    ),
    "test_contact_delete_keeps_the_work.py": (
        "the file shadows client, db_session and test_user with app-role versions, "
        "so the delete runs under the policy, and "
        "test_the_policy_hides_another_workspaces_customer reads another "
        "workspace's contact on an ordinary app-role session and requires zero"
    ),
    "test_one_number_one_spelling.py": (
        "the file shadows client, db_session and auth_headers with app-role "
        "versions, so the auditor's four spellings go through POST "
        "/v1/api/messages and the contact door under the policy, and each test "
        "reads the rows back to prove one customer rather than one answer"
    ),
    "test_contacts.py": (
        "the file shadows client, db_session, test_user and auth_headers with "
        "app-role versions, so all ten contacts tests run under the policy, and "
        "test_the_policy_hides_another_workspaces_contact reads another "
        "workspace's contacts on an ordinary app-role session and requires zero"
    ),
    "test_invoice_document_send.py": (
        "all nine send-document tests run as the app role (the file shadows client "
        "and db_session so the bodies are unchanged), and "
        "test_the_policy_hides_another_workspaces_invoice_document reads another "
        "workspace's invoice on an ordinary app-role session and requires zero"
    ),
    "test_discard_draft_invoice.py": (
        "the three HTTP tests (discard, password required, issued invoice refused) "
        "run as the app role, and test_the_policy_hides_another_workspaces_invoice "
        "reads another workspace's invoice on an ordinary app-role session and "
        "requires zero. The service-level tests in the same file call "
        "FinanceService directly and are NOT policy coverage"
    ),
    "test_unissued_invoice_payment.py": (
        "the draft refusal and the issued payment both run through the API as the "
        "app role, and test_the_policy_hides_another_workspaces_invoice reads "
        "another workspace's invoice on an ordinary app-role session with a tenant "
        "set and requires zero"
    ),
    "test_invoices_page_without_gaps.py": (
        "the paging tests read the invoice list as the app role and must see "
        "their own rows; test_the_policy_is_on_while_these_pages_are_read "
        "requires the same row to be invisible to another workspace"
    ),
    "test_deals.py": (
        "all fourteen tests run as the app role, from lead conversion through "
        "stage changes to the cross-workspace delete refusal; seeding is on the "
        "owner connection. test_the_policy_hides_another_workspaces_deal reads "
        "another workspace's deal on an ordinary app-role session with a tenant "
        "set and requires zero, and the same test on the owner connection reads "
        "one, which is how it was proved red"
    ),
    "test_a_closed_deal_is_finished.py": (
        "all six closed-deal tests run as the app role - the value and stage "
        "refusals, the lost-to-won refusal, reopening as its own audited action, "
        "reopening an open deal refused, and the conversion writing both the lead "
        "and the deal audit rows. test_the_policy_hides_another_workspaces_closed_"
        "deal_and_its_trail reads another workspace's closed deal and audit row on "
        "an ordinary app-role session with a tenant set and requires zero for both, "
        "and the same test on the owner connection reads one, which is how it was "
        "proved red"
    ),
    "test_a_deleted_deal_leaves_a_row.py": (
        "both tests run as the app role through a committing client, so the delete "
        "is one the policy allowed, and its commit and its audit row are read back "
        "through a second connection. test_the_policy_hides_another_workspaces_"
        "deleted_deal reads the audit row of the deal it deleted on an ordinary "
        "app-role session with a tenant set and requires one, and another "
        "workspace's audit row and deal and requires zero; the same test on the "
        "owner connection read the other workspace's row, which is how it was "
        "proved red"
    ),
    "test_an_audit_row_survives_its_request.py": (
        "every case in CASES runs as the app role through a committing client, so "
        "each audited write is one the policy allowed, and the row it left is read "
        "back through a second connection. test_the_policy_hides_another_workspaces_"
        "audit_row writes a lead in two workspaces through the API, then reads "
        "audit_logs on an ordinary app-role session with one tenant set: its own "
        "row is there and no row belonging to another workspace is. Proved red on "
        "the owner connection, which read 361 rows from other workspaces. The file's "
        "own CASES / NOT_MEASURED / WRITE_PATHS tables are what it claims and does "
        "not claim, and they are unchanged by the conversion"
    ),
    "test_a_suspended_workspace_is_closed.py": (
        "the workspace's own admin reads their own profile and is answered 200 "
        "before the suspension is required to refuse the same request with 403, "
        "and the same request is 200 again after the reinstatement - so the file "
        "measures the door closing and opening, not an empty database"
    ),
    "test_a_support_view_is_a_window.py": (
        "the window is opened as the app role and must show the workspace's own "
        "admin and its own contacts, while another workspace's admin is required "
        "to be absent from the same answer - so the file measures one workspace's "
        "rows, not an empty database"
    ),
    "test_leads_go_round_the_people.py": (
        "the rotation is served as the app role and must hand the first lead to "
        "the workspace's own first person before it wraps back to them, and the "
        "last case requires every owner chosen to belong to the workspace that "
        "asked - so the file measures the rotation and the boundary, not an empty "
        "database"
    ),
    "test_a_lead_nobody_owns.py": (
        "every case is served as the app role, and the control read is inside the "
        "last one: the caller's own workspace lists a lead it owns and a lead "
        "nobody owns before the unowned filter is asked to narrow to the second, "
        "so the file measures a filter over real rows rather than an empty answer"
    ),
    "test_the_console_lists_workspaces.py": (
        "the list is served as the app role and must carry the owner's own "
        "workspace, with its plan and its seat count, before it carries the "
        "second one; the same route on a normal session is refused with 403, and "
        "the access log it writes is readable only through the console's bypass "
        "connection - a workspace request reads zero rows there"
    ),
}

#: Files whose tests call a service directly instead of going through the API.
#: There is no request to serve as the app role, so there is nothing here to
#: convert: the service runs on whatever session the test hands it. Moving one of
#: these would mean running the service under an app-role session with a tenant
#: set, which is a different and smaller claim than "the API is confined to the
#: caller's workspace", so they are named rather than counted as covered.
SERVICE_LEVEL = {
    "test_invoice_email.py": (
        "calls invoice_email.send(db, ...) directly; there is no HTTP path in the "
        "file, so the policy is not what stops another workspace's invoice here - "
        "the service's own tenant argument is"
    ),
}

#: The money-and-trust files still on the owner connection, in the order they
#: should be converted. Each one needs its own control read before it moves off
#: this list.
NOT_CONVERTED = []
