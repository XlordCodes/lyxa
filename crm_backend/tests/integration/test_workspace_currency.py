# tests/integration/test_workspace_currency.py
"""
The workspace has a currency of its own.

Deals and inventory prices carry no code, so they are shown in the workspace
currency. An invoice carries its own code and keeps it: an invoice is a
document a customer holds, and its currency is part of the document. A
workspace that was never configured reads INR: this product issues rupee
invoices, so a workspace that starts anywhere else cannot issue one until
somebody changes it.
"""

import pytest
from httpx import AsyncClient

from app.models.crm import Contact
from app.models.tenant import Tenant


def _tenant(db_session, me) -> Tenant:
    return db_session.query(Tenant).filter(Tenant.id == me.tenant_id).first()


@pytest.mark.asyncio
async def test_a_new_workspace_starts_in_the_default_currency(
    client: AsyncClient, db_session, make_workspace_user, headers_for
):
    me = make_workspace_user()
    assert _tenant(db_session, me).currency == "INR"


@pytest.mark.asyncio
async def test_an_admin_can_set_the_workspace_currency(
    client: AsyncClient, db_session, make_workspace_user, headers_for
):
    me = make_workspace_user()

    res = await client.patch(
        f"/v1/api/tenants/{me.tenant_id}", json={"currency": "inr"}, headers=headers_for(me)
    )
    assert res.status_code == 200, res.text
    assert res.json()["currency"] == "INR", "the code is stored in capitals"
    assert _tenant(db_session, me).currency == "INR"

    # The profile carries it, because /tenants/{id} is admin-only and every
    # signed-in role needs the code to format money.
    me_res = await client.get("/v1/api/auth/users/me", headers=headers_for(me))
    assert me_res.status_code == 200, me_res.text
    assert me_res.json()["workspace_currency"] == "INR"


@pytest.mark.asyncio
async def test_a_code_that_is_not_three_letters_is_refused(
    client: AsyncClient, db_session, make_workspace_user, headers_for
):
    me = make_workspace_user()

    res = await client.patch(
        f"/v1/api/tenants/{me.tenant_id}", json={"currency": "rupees"}, headers=headers_for(me)
    )
    assert res.status_code == 422, res.text
    assert _tenant(db_session, me).currency == "INR", "a refused code changes nothing"


@pytest.mark.asyncio
async def test_another_workspace_answers_404(
    client: AsyncClient, db_session, make_workspace_user, headers_for
):
    me = make_workspace_user()
    other = make_workspace_user()

    res = await client.patch(
        f"/v1/api/tenants/{other.tenant_id}", json={"currency": "EUR"}, headers=headers_for(me)
    )
    # 404, not 403: a 403 confirms the id belongs to somebody.
    assert res.status_code == 404, res.text
    assert _tenant(db_session, other).currency == "INR"


@pytest.mark.asyncio
async def test_an_invoice_without_a_code_is_issued_in_the_workspace_currency(
    client: AsyncClient, db_session, make_workspace_user, headers_for
):
    me = make_workspace_user()
    tenant = _tenant(db_session, me)
    tenant.currency = "INR"
    db_session.commit()

    contact = Contact(
        tenant_id=me.tenant_id, name="Invoice Currency", email="inv@test.com", owner_id=me.id
    )
    db_session.add(contact)
    db_session.commit()
    db_session.refresh(contact)

    res = await client.post(
        "/v1/api/finance/invoices",
        json={
            "contact_id": contact.id,
            "items": [{"description": "Consulting", "quantity": 1, "unit_price": 1200}],
        },
        headers=headers_for(me),
    )
    assert res.status_code in (200, 201), res.text
    assert res.json()["currency"] == "INR", res.text


@pytest.mark.asyncio
async def test_an_invoice_keeps_the_code_it_was_given(
    client: AsyncClient, db_session, make_workspace_user, headers_for
):
    """
    The workspace currency is a fallback, not an override: an invoice already
    denominated in dollars stays in dollars after the workspace switches.
    """
    me = make_workspace_user()
    contact = Contact(
        tenant_id=me.tenant_id, name="Explicit Currency", email="exp@test.com", owner_id=me.id
    )
    db_session.add(contact)
    db_session.commit()
    db_session.refresh(contact)

    res = await client.post(
        "/v1/api/finance/invoices",
        json={
            "contact_id": contact.id,
            "currency": "usd",
            "items": [{"description": "Consulting", "quantity": 1, "unit_price": 500}],
        },
        headers=headers_for(me),
    )
    assert res.status_code in (200, 201), res.text
    assert res.json()["currency"] == "USD", res.text

    tenant = _tenant(db_session, me)
    tenant.currency = "INR"
    db_session.commit()

    listed = await client.get("/v1/api/finance/invoices", headers=headers_for(me))
    assert listed.status_code == 200, listed.text
    rows = listed.json()
    assert rows[0]["currency"] == "USD", "the invoice's own code wins over the workspace default"
