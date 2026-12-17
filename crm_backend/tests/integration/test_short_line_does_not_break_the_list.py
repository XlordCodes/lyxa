# tests/integration/test_short_line_does_not_break_the_list.py
"""
One short line description must not take the Finance page down.

The failure this is written against: a quote line of "Q1" was legal (quote lines
allowed one character), the conversion copied it into an invoice, and the invoice
response schema demanded three characters. From then on GET /finance/invoices
answered 500 for the whole workspace - every invoice in it, the export too - and
the row could not be fixed from inside the product, because the only way to reach
it was the list that no longer loaded.

Two rules, both deliberate:

- a response schema describes what the database can hold. Constraints belong on
  the input models, so a stored line serializes however short it is;
- quote lines and invoice lines obey the same rule, because they are the same
  thing at different stages and the conversion is the seam between them.
"""

import uuid
from decimal import Decimal

import pytest
from httpx import AsyncClient

pytestmark = pytest.mark.asyncio


async def _contact(client: AsyncClient, auth_headers: dict) -> int:
    response = await client.post(
        "/v1/api/contacts",
        json={"name": f"Short Line {uuid.uuid4().hex[:6]}", "email": f"{uuid.uuid4().hex[:8]}@test.com"},
        headers=auth_headers,
    )
    assert response.status_code in (200, 201), response.text
    return response.json()["id"]


async def _invoiceable_contact(client: AsyncClient, auth_headers: dict) -> int:
    """A customer with a billing state, without which no invoice can be issued."""
    response = await client.post(
        "/v1/api/contacts",
        json={
            "name": f"Short Line {uuid.uuid4().hex[:6]}",
            "email": f"{uuid.uuid4().hex[:8]}@test.com",
            "billing_state_code": "29",
        },
        headers=auth_headers,
    )
    assert response.status_code in (200, 201), response.text
    return response.json()["id"]


def _invoiceable(db, user):
    """A workspace that may issue: the issuer details are required to issue."""
    from app.models.tenant import Tenant

    tenant = db.query(Tenant).filter(Tenant.id == user.tenant_id).one()
    tenant.legal_name = "Northstar Trading"
    tenant.gstin = "33AABCN1234M1Z5"
    tenant.state_code = "33"
    tenant.address_line1 = "12 Mount Road"
    tenant.city = "Chennai"
    tenant.currency = "INR"
    db.commit()


async def test_a_one_character_line_converts_and_the_list_still_loads(
    client: AsyncClient, auth_headers: dict, test_user, db_session
):
    _invoiceable(db_session, test_user)
    contact_id = await _invoiceable_contact(client, auth_headers)

    quote = await client.post(
        "/v1/api/quotes",
        json={
            "contact_id": contact_id,
            "items": [
                {"description": "Q1", "quantity": "1", "unit_price": "100.00", "tax_rate_bp": 1800}
            ],
        },
        headers=auth_headers,
    )
    assert quote.status_code in (200, 201), quote.text
    quote_id = quote.json()["id"]

    accepted = await client.patch(
        f"/v1/api/quotes/{quote_id}/status", json={"status": "accepted"}, headers=auth_headers
    )
    assert accepted.status_code == 200, accepted.text

    converted = await client.post(f"/v1/api/quotes/{quote_id}/convert", headers=auth_headers)
    assert converted.status_code == 200, converted.text

    listing = await client.get("/v1/api/finance/invoices", headers=auth_headers)
    assert listing.status_code == 200, (
        "one short line description made the invoice list unreadable: " + listing.text
    )
    items = listing.json()
    assert items, "the converted invoice is not in the list"

    # The line kept the words it was given, rather than being rewritten to fit.
    invoice_id = converted.json().get("invoice_id") or converted.json().get("id")
    converted_invoice = next((row for row in items if row["id"] == invoice_id), None)
    assert converted_invoice is not None
    assert converted_invoice["items"][0]["description"] == "Q1"

    # And the single invoice is reachable on its own, which is how somebody would
    # fix it if it were wrong.
    detail = await client.get(f"/v1/api/finance/invoices/{converted_invoice['id']}", headers=auth_headers)
    assert detail.status_code == 200, detail.text


async def test_an_invoice_line_accepts_one_character_directly(
    client: AsyncClient, auth_headers: dict
):
    """The same rule on the hand-written path, not only through a conversion."""
    contact_id = await _contact(client, auth_headers)

    created = await client.post(
        "/v1/api/finance/invoices",
        json={
            "contact_id": contact_id,
            "items": [{"description": "A", "quantity": "1", "unit_price": "50.00"}],
        },
        headers=auth_headers,
    )
    assert created.status_code in (200, 201), created.text

    listing = await client.get("/v1/api/finance/invoices", headers=auth_headers)
    assert listing.status_code == 200, listing.text


async def test_an_empty_description_is_still_refused(client: AsyncClient, auth_headers: dict):
    """
    The rule that a person must type something did not go away with the minimum
    length; it moved to the input model, where a refusal is a sentence on a form
    rather than a 500 on a list.
    """
    contact_id = await _contact(client, auth_headers)

    created = await client.post(
        "/v1/api/finance/invoices",
        json={
            "contact_id": contact_id,
            "items": [{"description": "", "quantity": "1", "unit_price": "50.00"}],
        },
        headers=auth_headers,
    )
    assert created.status_code == 422, created.text
