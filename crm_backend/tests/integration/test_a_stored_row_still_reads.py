# tests/integration/test_a_stored_row_still_reads.py
"""
A row the database holds must still read.

A write rule enforced by a response model is a list that answers 500 for the
whole workspace because one row, written before the rule or by an import, holds
a value the form would not accept today. It happened three times: a contact with
an empty name, a malformed email or a bad GSTIN made GET /contacts answer 500
while GET /contacts/{id} answered 200 for the same row - the same rule, enforced
one field at a time, on the read path.

So this file writes the bad-but-storable value straight into the database, one
per constrained column, and asks the product for the list. The point is not the
value: it is that reading what is stored never depends on the form's opinion.

Where a column is nullable the bad value goes in anyway; where the database
refuses the value the test says so rather than pretending the case exists.
"""
import uuid
from datetime import datetime, timezone

import pytest
from httpx import AsyncClient
from sqlalchemy import text

pytestmark = pytest.mark.asyncio


# The rows go through the ordinary test session, whose commits are savepoints and
# roll back at the end of the test. The first version used the app-role fixture,
# which commits for real - and an empty-name contact left behind made a
# cross-tenant RLS test fail on a set it expects to hold exactly two names.


async def test_a_contact_row_with_values_the_form_would_refuse_still_reads(
    client: AsyncClient, db_session, auth_headers, test_user
):
    """
    Empty name, malformed email, bad GSTIN, a phone that is not a number.

    Every one of these is storable - the columns are text and the constraints
    are about presence, not shape - and every one of them used to be enforced by
    ContactOut, which turned one legacy row into a 500 on the whole list.
    """
    tenant = test_user
    db_session.execute(
        text(
            "INSERT INTO contacts (tenant_id, name, email, phone, gstin, created_at) "
            "VALUES (:t, '', 'not-an-email', '+910000000011', 'NOTAGSTIN', now())"
        ),
        {"t": tenant.tenant_id},
    )
    db_session.commit()

    listing = await client.get("/v1/api/contacts", headers=auth_headers)
    assert listing.status_code == 200, listing.text
    assert any(row["email"] == "not-an-email" for row in listing.json())

    detail_id = listing.json()[0]["id"]
    detail = await client.get(f"/v1/api/contacts/{detail_id}", headers=auth_headers)
    assert detail.status_code == 200, detail.text


async def test_a_lead_row_with_values_the_form_would_refuse_still_reads(
    client: AsyncClient, db_session, auth_headers, test_user
):
    tenant = test_user
    db_session.execute(
        text(
            "INSERT INTO leads (tenant_id, name, email, phone, status, created_at) "
            "VALUES (:t, '', 'not-an-email', '+910000000011', 'new', now())"
        ),
        {"t": tenant.tenant_id},
    )
    db_session.commit()

    listing = await client.get("/v1/api/leads/", headers=auth_headers)
    assert listing.status_code == 200, listing.text


async def test_a_product_row_with_values_the_form_would_refuse_still_reads(
    client: AsyncClient, db_session, auth_headers, test_user
):
    """A two-character SKU and a zero price are storable and must still list."""
    tenant = test_user
    db_session.execute(
        text(
            "INSERT INTO products (tenant_id, sku, name, price, stock, reorder_point, created_at) "
            "VALUES (:t, 'AB', 'X', 0, 0, 0, now())"
        ),
        {"t": tenant.tenant_id},
    )
    db_session.commit()

    listing = await client.get("/v1/api/inventory/products", headers=auth_headers)
    assert listing.status_code == 200, listing.text


async def test_an_activity_row_with_a_channel_the_form_would_refuse_still_reads(
    client: AsyncClient, db_session, auth_headers, test_user
):
    """
    An activity captured by a channel this product no longer knows.

    The capture form accepts a fixed set of channels; the column is text, so a
    row from an import or from a channel that was removed still sits there. The
    list must answer 200 for it - the alternative is a workspace whose activity
    feed dies because one old row names a channel nobody uses now.
    """
    db_session.execute(
        text(
            "INSERT INTO activities (tenant_id, channel, direction, body, occurred_at, created_at) "
            "VALUES (:t, 'carrier-pigeon', 'inbound', '', now(), now())"
        ),
        {"t": test_user.tenant_id},
    )
    db_session.commit()

    listing = await client.get("/v1/api/activities", headers=auth_headers)
    assert listing.status_code == 200, listing.text


async def test_an_audit_row_naming_an_entity_we_no_longer_have_still_reads(
    client: AsyncClient, db_session, auth_headers, test_user
):
    """The audit feed is a record. A row about a table we dropped must still list."""
    from app.models.audit import AuditLog

    db_session.add(
        AuditLog(
            tenant_id=test_user.tenant_id,
            entity="RetiredThing",
            entity_id=1,
            action="archive",
            changes={"note": {"old": None, "new": "gone"}},
            created_at=datetime.now(timezone.utc),
        )
    )
    db_session.commit()

    listing = await client.get("/v1/api/audit/logs", headers=auth_headers)
    assert listing.status_code == 200, listing.text


async def test_a_notification_with_no_link_and_no_body_still_reads(
    client: AsyncClient, db_session, auth_headers, test_user
):
    """A notification written by an older task carries neither; it must still list."""
    db_session.execute(
        text(
            "INSERT INTO notifications (tenant_id, user_id, kind, title, body, link, created_at) "
            "VALUES (:t, :u, 'retainer_due', '', NULL, NULL, now())"
        ),
        {"t": test_user.tenant_id, "u": test_user.id},
    )
    db_session.commit()

    listing = await client.get("/v1/api/notifications", headers=auth_headers)
    assert listing.status_code == 200, listing.text
