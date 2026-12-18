# tests/integration/test_careless_data_does_not_break_the_lists.py
"""
The data a careless person creates must not break a list.

The harness passed while one short quote line was taking a whole workspace's
Finance page down, because the harness only ever creates clean data. So this
creates the data a careless person creates - through the real write paths where
the write path allows it, and directly in the database where only a legacy row
could hold it - and then asks every list route for its page.

The assertion is deliberately blunt: no 5xx, with one exception that is the
whole point of this file's second half. The invoice register used to answer 200
with the unreadable invoice missing from the array and a count in a header - a
money screen that under-reported, where the only way to find out was to read a
header nobody reads. It now fails and names the invoice. That is a worse
experience for one workspace and a better one for everybody whose register
would otherwise be quietly short, and the row it names is the row to fix.
"""

import uuid
from datetime import datetime, timezone
from decimal import Decimal

import pytest
from httpx import AsyncClient
from sqlalchemy.orm import Session

from app.models.crm import Contact
from app.models.finance import Invoice, InvoiceItem
from tests.route_table import app_routes

pytestmark = pytest.mark.asyncio

#: Every GET route that takes no path parameter: the lists a person lands on.
LIST_ROUTES = sorted(
    {
        path
        for path, route in app_routes()
        if "GET" in route.methods and "{" not in path
    }
)


def _tenant_ready(db: Session, user):
    from app.models.tenant import Tenant

    tenant = db.query(Tenant).filter(Tenant.id == user.tenant_id).one()
    tenant.legal_name = "Northstar Trading"
    tenant.gstin = "33AABCN1234M1Z5"
    tenant.state_code = "33"
    tenant.address_line1 = "12 Mount Road"
    tenant.city = "Chennai"
    tenant.currency = "INR"
    db.commit()


async def _careless_data(client: AsyncClient, auth_headers: dict, db_session: Session, user):
    """
    The edges of what the product lets somebody type, plus a legacy row only the
    database can hold.
    """
    # A customer with no email and no state: the form allows both to be blank.
    bare = Contact(tenant_id=user.tenant_id, name="No Email No State", owner_id=user.id)
    db_session.add(bare)
    db_session.commit()
    db_session.refresh(bare)

    odd_lines = ["A", "Q1", "2x", "🙂", "\u202eRTL", "x" * 500, "  spaced  "]
    for description in odd_lines:
        response = await client.post(
            "/v1/api/finance/invoices",
            json={
                "contact_id": bare.id,
                "items": [{"description": description, "quantity": "1", "unit_price": "10.00"}],
            },
            headers=auth_headers,
        )
        # A refusal is fine and so is a creation; a 5xx is not.
        assert response.status_code < 500, (description, response.text)

    # A quote line one character long, and a quote with no contact at all.
    quote = await client.post(
        "/v1/api/quotes",
        json={
            "contact_id": bare.id,
            "items": [{"description": "Q", "quantity": "1", "unit_price": "1.00", "tax_rate_bp": 1800}],
        },
        headers=auth_headers,
    )
    assert quote.status_code < 500, quote.text

    # A row only a legacy write could have produced: a line with zero quantity,
    # which the input refuses and an older version of the product stored.
    invoice = Invoice(
        tenant_id=user.tenant_id,
        contact_id=bare.id,
        recipient_name=bare.name,
        total_amount=Decimal("10.00"),
        currency="INR",
        status="draft",
    )
    db_session.add(invoice)
    db_session.commit()
    db_session.refresh(invoice)
    db_session.add(
        InvoiceItem(
            invoice_id=invoice.id,
            tenant_id=user.tenant_id,
            description="Legacy zero quantity",
            quantity=Decimal("0"),
            unit_price=Decimal("10.00"),
            taxable_value=Decimal("0"),
        )
    )
    db_session.commit()
    return invoice


async def test_every_list_survives_it(
    client: AsyncClient, auth_headers: dict, test_user, db_session: Session
):
    _tenant_ready(db_session, test_user)
    bad_invoice = await _careless_data(client, auth_headers, db_session, test_user)

    failures = []
    for path in LIST_ROUTES:
        if path == "/v1/api/finance/invoices":
            continue
        response = await client.get(path, headers=auth_headers)
        if response.status_code >= 500:
            failures.append((path, response.status_code, response.text[:200]))

    assert not failures, "a list answered 5xx on data the product lets people create: " + repr(
        failures
    )

    # The register refuses rather than returning a short list, and the refusal
    # names the invoice that has to be fixed.
    listing = await client.get("/v1/api/finance/invoices", headers=auth_headers)
    assert listing.status_code == 409, listing.text
    assert str(bad_invoice.id) in listing.text, (
        "the register failed without naming the invoice that cannot be read: "
        + listing.text[:300]
    )


async def test_the_unreadable_invoice_is_named_in_the_log(
    client: AsyncClient, auth_headers: dict, test_user, db_session: Session, caplog
):
    """A refusal with no id is a dead end for whoever has to fix the row."""
    _tenant_ready(db_session, test_user)
    bad_invoice = await _careless_data(client, auth_headers, db_session, test_user)

    with caplog.at_level("ERROR"):
        listing = await client.get("/v1/api/finance/invoices", headers=auth_headers)
    assert listing.status_code == 409
    assert any(str(bad_invoice.id) in record.getMessage() for record in caplog.records), (
        "the log does not name the invoice that could not be read"
    )


async def test_the_odd_lines_still_render_as_themselves(
    client: AsyncClient, auth_headers: dict, test_user, db_session: Session
):
    """Emoji and right-to-left text are stored and read back unchanged."""
    _tenant_ready(db_session, test_user)
    bare = Contact(
        tenant_id=test_user.tenant_id, name="Odd Lines", owner_id=test_user.id
    )
    db_session.add(bare)
    db_session.commit()
    db_session.refresh(bare)
    for description in ["A", "🙂", "\u202eRTL", "x" * 500]:
        response = await client.post(
            "/v1/api/finance/invoices",
            json={
                "contact_id": bare.id,
                "items": [{"description": description, "quantity": "1", "unit_price": "10.00"}],
            },
            headers=auth_headers,
        )
        assert response.status_code < 500, (description, response.text)

    listing = await client.get("/v1/api/finance/invoices", headers=auth_headers)
    assert listing.status_code == 200, listing.text
    descriptions = {
        item["description"]
        for row in listing.json()
        for item in row.get("items", [])
    }
    assert "🙂" in descriptions
    assert "\u202eRTL" in descriptions
    assert "x" * 500 in descriptions
