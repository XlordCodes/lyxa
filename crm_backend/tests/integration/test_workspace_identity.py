# tests/integration/test_workspace_identity.py
"""
The workspace's own tax identity: what an invoice cannot be issued without.

The gap this closes: issuing refuses until the workspace has a legal name,
GSTIN, state and address, and the only write route carried none of those fields.
On a real workspace the invoice screen could only ever refuse.
"""

import pytest

from app.models.tenant import Tenant
from app.services import gst_identity

pytestmark = pytest.mark.asyncio

IDENTITY = {
    "legal_name": "Northstar Trading",
    "gstin": "33AABCN1234M1ZO",
    "state_code": "33",
    "address_line1": "12 Mount Road",
    "city": "Chennai",
    "postal_code": "600002",
}


async def test_an_admin_sets_the_identity_and_reads_it_back(
    client, db_session, make_workspace_user, headers_for
):
    me = make_workspace_user()

    saved = await client.patch(
        f"/v1/api/tenants/{me.tenant_id}", json=IDENTITY, headers=headers_for(me)
    )
    assert saved.status_code == 200, saved.text

    db_session.expire_all()
    tenant = db_session.query(Tenant).filter(Tenant.id == me.tenant_id).one()
    assert tenant.legal_name == "Northstar Trading"
    assert tenant.gstin == "33AABCN1234M1ZO"
    assert tenant.state_code == "33"
    assert tenant.postal_code == "600002"


async def test_the_gstin_check_digit_is_enforced(client, make_workspace_user, headers_for):
    me = make_workspace_user()

    refused = await client.patch(
        f"/v1/api/tenants/{me.tenant_id}",
        json={**IDENTITY, "gstin": "33AABCN1234M1Z9"},
        headers=headers_for(me),
    )

    assert refused.status_code == 422
    assert "check digit" in refused.text


async def test_a_state_code_that_is_not_a_gst_state_is_refused(
    client, make_workspace_user, headers_for
):
    me = make_workspace_user()

    refused = await client.patch(
        f"/v1/api/tenants/{me.tenant_id}",
        json={**IDENTITY, "state_code": "99"},
        headers=headers_for(me),
    )

    assert refused.status_code == 422
    assert "not a GST state code" in refused.text


async def test_half_an_address_is_refused(client, make_workspace_user, headers_for):
    """An address that prints half a document is worse than none."""
    me = make_workspace_user()

    refused = await client.patch(
        f"/v1/api/tenants/{me.tenant_id}",
        json={"legal_name": "Northstar Trading", "gstin": IDENTITY["gstin"], "state_code": "33"},
        headers=headers_for(me),
    )

    assert refused.status_code == 422
    assert "PIN code" in refused.text or "city" in refused.text


async def test_a_member_cannot_set_the_identity(client, make_workspace_user, headers_for):
    member = make_workspace_user(role="member")

    refused = await client.patch(
        f"/v1/api/tenants/{member.tenant_id}", json=IDENTITY, headers=headers_for(member)
    )

    assert refused.status_code == 403


async def test_the_identity_stays_editable_after_the_first_invoice(
    client, db_session, make_workspace_user, headers_for
):
    """
    A business moves, changes its name and fixes a typo. The freeze is gone: an
    invoice keeps the details it was issued under, so editing the workspace
    cannot rewrite a document already in a customer's hands.
    """
    me = make_workspace_user()
    await client.patch(f"/v1/api/tenants/{me.tenant_id}", json=IDENTITY, headers=headers_for(me))

    db_session.expire_all()
    tenant = db_session.query(Tenant).filter(Tenant.id == me.tenant_id).one()
    from datetime import datetime, timezone

    tenant.first_invoice_issued_at = datetime.now(timezone.utc)
    db_session.commit()

    renamed = await client.patch(
        f"/v1/api/tenants/{me.tenant_id}",
        json={"legal_name": "Northstar Trading Private Limited"},
        headers=headers_for(me),
    )

    assert renamed.status_code == 200, renamed.text


def test_the_published_examples_pass_the_check_digit():
    """Two GSTINs published as valid, so the algorithm is checked against the world."""
    assert gst_identity.gstin_problem("27AAPFU0939F1ZV") is None
    assert gst_identity.gstin_problem("29AAGCB7383J1Z4") is None


def test_a_transposition_is_caught():
    """The failure a shape check cannot see."""
    assert gst_identity.gstin_problem("27AAPFU0939F1VZ") is not None
