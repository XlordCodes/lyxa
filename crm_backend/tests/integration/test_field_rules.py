"""
Field rules: what each role may read off the same record.

A viewer is the read-only role, and read-only does not include money. These
tests fetch one invoice as all three roles and diff the JSON keys, so the rule
is the response shape itself rather than a filter someone has to remember. The
assistant is tested the same way: it must refuse a viewer with a sentence that
says what they can do about it, not quietly answer less.
"""
import pytest

from app.core.roles import ROLE_ADMIN, ROLE_MEMBER, ROLE_VIEWER
from app.models.finance import Invoice
from app.services.ai_tools import ToolError, run_tool, tools_for

pytestmark = pytest.mark.asyncio

BILLING_KEYS = {
    "total_amount",
    "subtotal",
    "tax_total",
    "amount_paid",
    "balance",
    "items",
    "payments",
    "recipient_gstin",
    "place_of_supply_state_code",
}


@pytest.fixture
def workspace(test_workspace):
    """conftest's test_workspace is (tenant, roles); these tests want the tenant."""
    tenant, _roles = test_workspace
    return tenant


@pytest.fixture
def owner(make_workspace_user, workspace):
    return make_workspace_user(role=ROLE_ADMIN, tenant_id=workspace.id, name="Owner")


@pytest.fixture
def invoice(db_session, workspace, owner):
    from app.models.crm import Contact

    contact = Contact(
        tenant_id=workspace.id,
        owner_id=owner.id,
        name="Ravi Kumar",
        phone="+919000000901",
        billing_address="12 Market Road, Chennai",
        billing_state_code="33",
    )
    db_session.add(contact)
    db_session.commit()

    row = Invoice(
        tenant_id=workspace.id,
        contact_id=contact.id,
        total_amount="11800.00",
        subtotal="10000.00",
        tax_total="1800.00",
        currency="INR",
        status="issued",
        invoice_number="INV/2026-27/0001",
    )
    db_session.add(row)
    db_session.commit()
    db_session.refresh(row)
    return row


async def _keys_for(client, headers, invoice_id):
    response = await client.get(f"/v1/api/finance/invoices/{invoice_id}", headers=headers)
    assert response.status_code == 200, response.text
    return set(response.json().keys())


async def test_the_three_roles_see_the_same_invoice_differently(
    client, headers_for, make_workspace_user, workspace, invoice
):
    admin = make_workspace_user(role=ROLE_ADMIN, tenant_id=workspace.id, name="Admin")
    member = make_workspace_user(role=ROLE_MEMBER, tenant_id=workspace.id, name="Member")
    viewer = make_workspace_user(role=ROLE_VIEWER, tenant_id=workspace.id, name="Viewer")

    admin_keys = await _keys_for(client, headers_for(admin), invoice.id)
    member_keys = await _keys_for(client, headers_for(member), invoice.id)
    viewer_keys = await _keys_for(client, headers_for(viewer), invoice.id)

    # Admin and member read the whole invoice, money included.
    assert BILLING_KEYS <= admin_keys
    assert BILLING_KEYS <= member_keys

    # A viewer reads the document's identity and none of its money.
    assert not (BILLING_KEYS & viewer_keys), (
        f"a viewer was shown billing fields: {sorted(BILLING_KEYS & viewer_keys)}"
    )
    assert {"invoice_number", "status", "due_date", "contact_name"} <= viewer_keys
    # And the shape is narrower, not blanked: the keys are absent, not null.
    assert viewer_keys < admin_keys


async def test_the_list_route_narrows_the_same_way(client, headers_for, make_workspace_user, workspace, invoice):
    viewer = make_workspace_user(role=ROLE_VIEWER, tenant_id=workspace.id, name="Viewer")
    response = await client.get("/v1/api/finance/invoices", headers=headers_for(viewer))
    assert response.status_code == 200, response.text
    body = response.json()
    assert body, "the viewer saw no invoices at all"
    assert not (BILLING_KEYS & set(body[0].keys()))


async def test_a_viewer_cannot_read_the_tax_identity_or_the_tax_summary(
    client, headers_for, make_workspace_user, workspace
):
    viewer = make_workspace_user(role=ROLE_VIEWER, tenant_id=workspace.id, name="Viewer")
    member = make_workspace_user(role=ROLE_MEMBER, tenant_id=workspace.id, name="Member")

    for path in (
        "/v1/api/finance/gst/supplier",
        "/v1/api/finance/gst/summary?from_date=2026-04-01T00:00:00&to_date=2026-05-01T00:00:00",
    ):
        refused = await client.get(path, headers=headers_for(viewer))
        assert refused.status_code == 403, f"{path} answered a viewer with {refused.status_code}"
        allowed = await client.get(path, headers=headers_for(member))
        assert allowed.status_code == 200, f"{path} refused a member: {allowed.text}"


def test_the_assistant_does_not_offer_a_viewer_the_ledger(db_session, workspace):
    offered = {tool.name for tool in tools_for(db_session, workspace.id, role=ROLE_VIEWER)}
    as_member = {tool.name for tool in tools_for(db_session, workspace.id, role=ROLE_MEMBER)}

    assert "list_invoices" in as_member
    assert "unpaid_total" in as_member
    assert not ({"list_invoices", "unpaid_total", "revenue_for_period"} & offered)


def test_the_assistant_refusal_names_the_role_and_the_way_out(db_session, workspace):
    with pytest.raises(ToolError) as refused:
        run_tool("unpaid_total", db_session, workspace.id, {}, role=ROLE_VIEWER)

    message = str(refused.value)
    assert "viewer" in message.lower()
    assert "admin" in message.lower()
    assert "member" in message.lower()


def test_a_member_still_gets_the_ledger_from_the_assistant(db_session, workspace):
    result = run_tool("unpaid_total", db_session, workspace.id, {}, role=ROLE_MEMBER)
    assert result.columns
