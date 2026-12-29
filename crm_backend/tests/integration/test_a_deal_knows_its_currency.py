# tests/integration/test_a_deal_knows_its_currency.py
"""
A deal's value is worth something, and now it says what.

The finding: invoices have carried their own currency since they were written,
because an invoice is a document somebody was quoted a number in. Deals did not.
Every deal ever written was read in whatever the workspace's currency happened to
be at the time of reading, so a workspace that changed from dollars to rupees
silently rewrote what last year's pipeline was worth - and no screen said so.

The rule this pins: a document carries the workspace's currency at the moment it is
written, and keeps it. Changing the workspace's currency changes what it charges
from now on, not what it charged last year.

It also pins the other half: the rule for "which currency does a new document
carry" was spelled four times with two different fallbacks (USD in two places, INR
in the others), which is why it is one resolver now.
"""

import uuid

import pytest
from httpx import AsyncClient

from app.models.crm import Contact, Deal
from app.models.tenant import Tenant
from app.services.money import DEFAULT_CURRENCY, new_document_currency
from tests.stages import stage_id_for

pytestmark = pytest.mark.asyncio


@pytest.fixture
def workspace(test_workspace, db_session):
    tenant, _roles = test_workspace
    db_session.add(tenant)
    db_session.commit()
    db_session.refresh(tenant)
    return tenant


def _customer(db_session, tenant_id: int, owner_id: int):
    row = Contact(
        tenant_id=tenant_id,
        name="Asha",
        phone=f"+9198{uuid.uuid4().int % 10**8:08d}",
        owner_id=owner_id,
    )
    db_session.add(row)
    db_session.commit()
    db_session.refresh(row)
    return row


async def test_a_deal_is_written_in_the_workspace_currency(
    client: AsyncClient, auth_headers, db_session, workspace, test_user
):
    """The code comes from the workspace at the moment the deal is written."""
    workspace.currency = "USD"
    db_session.add(workspace)
    db_session.commit()
    customer = _customer(db_session, workspace.id, test_user.id)

    res = await client.post(
        "/v1/api/deals/",
        json={"contact_id": customer.id, "value_cents": 250000, "stage_id": stage_id_for(db_session, workspace.id, "qualified")},
        headers=auth_headers,
    )

    assert res.status_code == 201, res.text
    assert res.json()["currency"] == "USD"
    db_session.expire_all()
    assert db_session.get(Deal, res.json()["id"]).currency == "USD"


async def test_changing_the_workspace_currency_does_not_relabel_an_old_deal(
    client: AsyncClient, auth_headers, db_session, workspace, test_user
):
    """
    The one that matters: a currency change is not a rewrite of history.

    A deal written in rupees is worth rupees next year, whatever the workspace
    charges then.
    """
    customer = _customer(db_session, workspace.id, test_user.id)
    created = await client.post(
        "/v1/api/deals/",
        json={"contact_id": customer.id, "value_cents": 100000, "stage_id": stage_id_for(db_session, workspace.id, "qualified")},
        headers=auth_headers,
    )
    assert created.status_code == 201, created.text
    deal_id = created.json()["id"]
    written_in = created.json()["currency"]
    assert written_in == workspace.currency

    # The workspace moves to another currency, the way a business that starts
    # exporting would.
    tenant = db_session.get(Tenant, workspace.id)
    tenant.currency = "USD" if written_in != "USD" else "INR"
    db_session.add(tenant)
    db_session.commit()

    # There is no single-deal read: the board asks for a list, so this asks the
    # same way and finds the row it wrote.
    read = await client.get("/v1/api/deals/", headers=auth_headers)

    assert read.status_code == 200, read.text
    row = next(deal for deal in read.json() if deal["id"] == deal_id)
    assert row["currency"] == written_in, (
        "the deal was relabelled by a change to the workspace's currency"
    )
    assert tenant.currency != written_in, "the test did not actually change the currency"


async def test_a_converted_lead_hands_its_deal_the_currency(
    client: AsyncClient, auth_headers, db_session, workspace, test_user
):
    """The conversion path writes a deal too, and it goes through the same resolver."""
    workspace.currency = "EUR"
    db_session.add(workspace)
    db_session.commit()
    customer = _customer(db_session, workspace.id, test_user.id)

    from app.models.crm import Lead

    lead = Lead(tenant_id=workspace.id, name="Export enquiry", contact_id=customer.id, owner_id=test_user.id)
    db_session.add(lead)
    db_session.commit()
    db_session.refresh(lead)

    res = await client.post(
        f"/v1/api/leads/{lead.id}/convert?value_cents=500000",
        headers=auth_headers,
    )

    assert res.status_code in (200, 201), res.text
    body = res.json()
    deal = body.get("deal") or body
    assert deal.get("currency") == "EUR", body


def test_the_resolver_is_the_only_answer_for_a_new_document(
    db_session, workspace
):
    """
    One function, and the same answer wherever it is asked.

    The four spellings this replaces disagreed only when the workspace row could
    not be read - USD in two places and INR in the others - which is exactly the
    kind of disagreement nobody finds until it matters.
    """
    tenant = db_session.get(Tenant, workspace.id)
    tenant.currency = "GBP"
    db_session.add(tenant)
    db_session.commit()

    assert new_document_currency(db_session, workspace.id) == "GBP"
    assert new_document_currency(db_session, 10**9) == DEFAULT_CURRENCY
