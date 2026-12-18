"""
A customer can be deleted while their invoices stay, and the invoice keeps its name.

Deleting a customer with invoices in their name was refused with "Void or
reassign them before deleting the customer" - a sentence that asked the person to
invent a customer to hold somebody else's history. An invoice is a money record:
it keeps the name it was issued under, and that name is already stored on the row.

So the customer goes, the invoice stays with their name on it and no reference to
a row that is gone, and the paths that would have reached through that reference
say something true instead of crashing.
"""

import uuid
from decimal import Decimal

import pytest
from httpx import AsyncClient
from sqlalchemy import text

from tests.conftest import confirmed

pytestmark = pytest.mark.asyncio


def _customer(db, tenant_id, owner_id, name="Leaving Customer"):
    from app.models.crm import Contact

    contact = Contact(
        tenant_id=tenant_id,
        name=f"{name} {uuid.uuid4().hex[:4]}",
        email=f"{uuid.uuid4().hex[:8]}@buyer.example",
        owner_id=owner_id,
    )
    db.add(contact)
    db.commit()
    db.refresh(contact)
    return contact


def _invoice(db, tenant_id, contact_id):
    from app.models.finance import Invoice

    invoice = Invoice(tenant_id=tenant_id, contact_id=contact_id, total_amount=Decimal("1200.00"))
    db.add(invoice)
    db.commit()
    db.refresh(invoice)
    return invoice


async def test_the_customer_goes_and_the_invoice_keeps_their_name(
    client: AsyncClient, db_session, make_workspace_user, headers_for
):
    me = make_workspace_user()
    contact = _customer(db_session, me.tenant_id, me.id, "Asha Rao")
    invoice = _invoice(db_session, me.tenant_id, contact.id)
    name = contact.name

    deleted = await client.delete(
        f"/v1/api/contacts/{contact.id}", headers=confirmed(headers_for(me))
    )
    assert deleted.status_code in (200, 204), deleted.text

    db_session.expire_all()
    row = db_session.execute(
        text("SELECT contact_id, recipient_name FROM invoices WHERE id = :id"),
        {"id": invoice.id},
    ).mappings().one()
    assert row["contact_id"] is None, "the invoice still points at a customer that is gone"
    assert row["recipient_name"] == name, (
        "the invoice lost the name it was issued under, which is the one thing a "
        f"money record must keep: {row['recipient_name']!r}"
    )


async def test_issuing_an_invoice_whose_customer_is_gone_says_so(
    client: AsyncClient, db_session, make_workspace_user, headers_for
):
    me = make_workspace_user()
    contact = _customer(db_session, me.tenant_id, me.id)
    invoice = _invoice(db_session, me.tenant_id, contact.id)
    await client.delete(f"/v1/api/contacts/{contact.id}", headers=confirmed(headers_for(me)))

    res = await client.post(
        f"/v1/api/finance/invoices/{invoice.id}/issue",
        json={"items": [{"item_id": 0, "hsn_sac": "998311", "unit": "HRS", "tax_rate_bp": 1800}]},
        headers=headers_for(me),
    )
    assert res.status_code in (400, 409), res.text
    assert "customer was deleted" in res.text, res.text
    assert "id None" not in res.text, "the product talked to itself about a missing id"


async def test_dunning_does_not_chase_a_deleted_customer(
    client: AsyncClient, db_session, make_workspace_user, headers_for
):
    from datetime import datetime, timezone

    from app.services import dunning

    me = make_workspace_user()
    contact = _customer(db_session, me.tenant_id, me.id)
    invoice = _invoice(db_session, me.tenant_id, contact.id)
    await client.delete(f"/v1/api/contacts/{contact.id}", headers=confirmed(headers_for(me)))

    # The reminder sweep reads every unpaid invoice and the customer behind it.
    # One whose customer asked to be deleted has nobody to chase, and the sweep
    # must say so by leaving it out rather than falling over on a missing row.
    planned = dunning.plan(db_session, me.tenant_id, datetime.now(timezone.utc))
    assert all(item.invoice.id != invoice.id for item in planned), (
        "a deleted customer is still being chased"
    )


async def test_the_invoice_export_still_names_a_deleted_customer(
    client: AsyncClient, db_session, make_workspace_user, headers_for
):
    from app.services import export_datasets

    me = make_workspace_user()
    contact = _customer(db_session, me.tenant_id, me.id)
    invoice = _invoice(db_session, me.tenant_id, contact.id)
    name = contact.name
    await client.delete(f"/v1/api/contacts/{contact.id}", headers=confirmed(headers_for(me)))

    dataset = export_datasets.invoices(db_session, me.tenant_id)
    # pages is a generator: read it once, or the second pass is silently empty.
    objects = [obj for page in dataset.pages for obj in page]
    dataset_rows = [list(dataset.row_for(obj)) for obj in objects]
    assert dataset_rows, "the export came back empty"
    column = dataset.header.index("recipient_name")
    assert any(row[column] == name for row in dataset_rows), (
        "the export lost the customer's name from an invoice that kept it"
    )


async def test_the_register_still_shows_an_invoice_whose_customer_is_gone(
    client: AsyncClient, db_session, make_workspace_user, headers_for
):
    """
    The register is where the money is counted, so the row has to be there.

    It was not: the response model still required contact_id, so the row failed
    to serialize and the list dropped it while X-Total-Count still counted it -
    200 with one invoice missing. A screen that under-reports money is worse
    than one that refuses.
    """
    me = make_workspace_user()
    contact = _customer(db_session, me.tenant_id, me.id)
    invoice = _invoice(db_session, me.tenant_id, contact.id)
    name = contact.name
    await client.delete(f"/v1/api/contacts/{contact.id}", headers=confirmed(headers_for(me)))

    one = await client.get(f"/v1/api/finance/invoices/{invoice.id}", headers=headers_for(me))
    assert one.status_code == 200, one.text
    assert one.json()["contact_id"] is None

    listing = await client.get("/v1/api/finance/invoices", headers=headers_for(me))
    assert listing.status_code == 200, listing.text
    rows = [row for row in listing.json() if row["id"] == invoice.id]
    assert rows, "the register left out an invoice that still exists"
    assert rows[0]["contact_id"] is None
    assert rows[0]["contact_name"] == name
    assert int(listing.headers["x-total-count"]) == len(listing.json())


async def test_opening_an_invoice_that_cannot_be_read_says_which_one(
    client: AsyncClient, db_session, make_workspace_user, headers_for, monkeypatch
):
    """
    The route a person reaches by opening the row the register named.

    It answered the scrubbed 500 - "something went wrong on our side" - which
    cannot say which invoice or why, while the register beside it names both.
    """
    from app.api import finance as finance_api
    from pydantic import ValidationError

    me = make_workspace_user()
    contact = _customer(db_session, me.tenant_id, me.id)
    invoice = _invoice(db_session, me.tenant_id, contact.id)

    def explode(role, row):
        raise ValidationError.from_exception_data(
            "InvoiceResponse",
            [{"type": "int_type", "loc": ("contact_id",), "input": None}],
        )

    monkeypatch.setattr(finance_api, "invoice_view", explode)

    response = await client.get(f"/v1/api/finance/invoices/{invoice.id}", headers=headers_for(me))

    assert response.status_code == 409, response.text
    body = response.text
    assert str(invoice.id) in body, "the refusal does not name the invoice"
    assert "cannot be read" in body
