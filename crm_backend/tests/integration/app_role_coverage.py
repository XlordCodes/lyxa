"""Which integration files run under the row level security policy, and which do not.

Most of the suite runs the app on the owner connection, which is a superuser in
CI, so every policy is bypassed for the requests it makes. A file only tests the
policy when it serves the API over the product's role, which is what
``app_role_client`` in tests/conftest.py does, and it only means something when
the file also reads its own workspace's data as a control - otherwise an empty
database passes every isolation check.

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
    "test_pay_provider.py": (
        "the pay page and the signed webhook run as the app role, with the "
        "identity session carrying the cross-tenant bypass the product declares, "
        "and test_the_policy_hides_another_workspaces_invoice_from_the_app_role "
        "reads another workspace's invoice on an ordinary session with a tenant "
        "set and requires zero"
    ),
    "test_invoices_page_without_gaps.py": (
        "the paging tests read the invoice list as the app role and must see "
        "their own rows; test_the_policy_is_on_while_these_pages_are_read "
        "requires the same row to be invisible to another workspace"
    ),
}

#: The money-and-trust files still on the owner connection, in the order they
#: should be converted. Each one needs its own control read before it moves off
#: this list.
NOT_CONVERTED = [
    "test_unissued_invoice_payment.py",
    "test_discard_draft_invoice.py",
    "test_invoice_document_send.py",
    "test_invoice_email.py",
    "test_contacts.py",
    "test_contact_delete_keeps_the_work.py",
    "test_deals.py",
    "test_a_closed_deal_is_finished.py",
    "test_a_deleted_deal_leaves_a_row.py",
    "test_an_audit_row_survives_its_request.py",
]
