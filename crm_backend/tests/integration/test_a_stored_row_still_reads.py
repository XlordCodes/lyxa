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


async def test_a_campaign_row_written_before_a_field_was_required_still_reads(
    client: AsyncClient, db_session, auth_headers, test_user
):
    """
    A campaign whose name, channel, language and status are all NULL, and a
    message in it whose status never got recorded.

    All of them are nullable in ``bulk_jobs`` and ``bulk_messages`` and
    non-optional in the response models. The product always writes them - the
    ORM's defaults fill the three it does not ask for - so NULL arrives by
    import, or from before a default existed, and one such row answered 500 for
    the whole board: every campaign in the workspace, gone, because of one.
    """
    db_session.execute(
        text(
            "INSERT INTO bulk_jobs (tenant_id, template_name, name, channel, language_code, status, created_at) "
            "VALUES (:t, 'order_update', NULL, NULL, NULL, NULL, now())"
        ),
        {"t": test_user.tenant_id},
    )
    db_session.execute(
        text(
            "INSERT INTO bulk_messages (job_id, tenant_id, to_number, status) "
            "SELECT id, :t, '+910000000012', NULL FROM bulk_jobs "
            "WHERE tenant_id = :t AND template_name = 'order_update'"
        ),
        {"t": test_user.tenant_id},
    )
    db_session.commit()

    listing = await client.get("/v1/api/campaigns", headers=auth_headers)
    assert listing.status_code == 200, listing.text
    row = next(r for r in listing.json() if r["template_name"] == "order_update")
    assert row["name"] == "order_update"
    assert row["channel"] == "whatsapp"
    assert row["language_code"] == "en_US"
    assert row["status"] == "queued"
    # Counted, not dropped: the total the board shows has to agree with the
    # report's own recipient count, and it is not "pending" because it is not in
    # a queue.
    assert row["counts"] == {"unknown": 1}

    detail = await client.get(f"/v1/api/campaigns/{row['id']}", headers=auth_headers)
    assert detail.status_code == 200, detail.text
    assert detail.json()["status"] == "queued"


async def test_a_whatsapp_template_the_database_would_refuse_is_refused_there(
    client: AsyncClient, db_session, auth_headers, test_user
):
    """
    There is no bad-but-storable template, and the test says so rather than
    pretending the case exists.

    ``status`` and ``category`` carry CHECK constraints against Meta's own
    vocabulary, and ``name``, ``language`` and ``components`` are NOT NULL, so
    the database refuses every value the response model would refuse. The half
    that can still regress is the read: a good row, in a workspace that also has
    rows at every status, lists.
    """
    from sqlalchemy.exc import IntegrityError

    with pytest.raises(IntegrityError):
        with db_session.begin_nested():
            db_session.execute(
                text(
                    "INSERT INTO whatsapp_templates (tenant_id, name, language, category, status, components) "
                    "VALUES (:t, 'refused_status', 'en_US', 'MARKETING', 'IN_REVIEW', '[]')"
                ),
                {"t": test_user.tenant_id},
            )

    with pytest.raises(IntegrityError):
        with db_session.begin_nested():
            db_session.execute(
                text(
                    "INSERT INTO whatsapp_templates (tenant_id, name, language, category, status, components) "
                    "VALUES (:t, 'refused_components', 'en_US', 'MARKETING', 'DRAFT', NULL)"
                ),
                {"t": test_user.tenant_id},
            )

    db_session.execute(
        text(
            "INSERT INTO whatsapp_templates (tenant_id, name, language, category, status, components, rejection_reason) "
            "VALUES (:t, 'order_update', 'en_US', 'UTILITY', 'REJECTED', "
            "'[{\"type\": \"BODY\", \"text\": \"Your order is on its way\"}]', 'Template text is too long')"
        ),
        {"t": test_user.tenant_id},
    )
    db_session.commit()

    listing = await client.get("/v1/api/whatsapp/templates", headers=auth_headers)
    assert listing.status_code == 200, listing.text
    row = next(r for r in listing.json() if r["name"] == "order_update")
    # Meta's reason is stored as it arrived and read back in its own words.
    assert row["rejection_reason"] == "Template text is too long"
    assert row["components"][0]["type"] == "BODY"


async def test_a_stored_file_whose_bytes_are_gone_says_so(
    client: AsyncClient, db_session, auth_headers, test_user
):
    """
    The row survives, the bytes do not: a restored database, a volume replaced,
    a file removed by hand.

    The download refuses with a sentence and a 404 rather than a 500, and it
    refuses before it reads anything: the row is the record of an upload, not a
    promise that the bytes are still on this disk.
    """
    stored_name = uuid.uuid4().hex
    db_session.execute(
        text(
            "INSERT INTO stored_files (tenant_id, filename, stored_name, mime_type, byte_size, sha256, created_at) "
            "VALUES (:t, 'invoice.pdf', :s, 'application/pdf', 12, :h, now())"
        ),
        {"t": test_user.tenant_id, "s": stored_name, "h": "0" * 64},
    )
    db_session.commit()
    file_id = db_session.execute(
        text("SELECT id FROM stored_files WHERE stored_name = :s"), {"s": stored_name}
    ).scalar()

    res = await client.get(f"/v1/api/files/{file_id}", headers=auth_headers)
    assert res.status_code == 404, res.text
    assert "no longer stored" in res.json()["detail"]


async def test_an_export_job_naming_a_kind_and_status_we_no_longer_offer_still_reads(
    client: AsyncClient, db_session, auth_headers, test_user
):
    """
    ``kind`` and ``status`` are text with no CHECK: a job asked for by a version
    that offered another dataset, or holding a status this version does not
    know, is still a row.

    The screen reads it, and the download refuses it as not ready rather than
    answering 500 - a record of asking is not an error just because the answer
    changed shape.
    """
    db_session.execute(
        text(
            "INSERT INTO export_jobs (tenant_id, kind, status, truncated, created_at) "
            "VALUES (:t, 'purchase-orders', 'cancelled', false, now())"
        ),
        {"t": test_user.tenant_id},
    )
    db_session.commit()
    job_id = db_session.execute(
        text(
            "SELECT id FROM export_jobs WHERE tenant_id = :t AND kind = 'purchase-orders'"
        ),
        {"t": test_user.tenant_id},
    ).scalar()

    detail = await client.get(f"/v1/api/exports/jobs/{job_id}", headers=auth_headers)
    assert detail.status_code == 200, detail.text
    assert detail.json()["status"] == "cancelled"

    download = await client.get(
        f"/v1/api/exports/jobs/{job_id}/download", headers=auth_headers
    )
    assert download.status_code == 409, download.text
    assert "not ready" in download.json()["detail"]


async def test_an_export_job_whose_file_is_gone_says_so(
    client: AsyncClient, db_session, auth_headers, test_user
):
    """
    Ready, unexpired, and the file is not on disk - the retention sweep ran in
    another process, or the volume was restored from before the export.

    A 410 with a sentence the person can act on, not a 500: the export was made,
    and it is no longer here.
    """
    stored_name = uuid.uuid4().hex
    db_session.execute(
        text(
            "INSERT INTO export_jobs (tenant_id, kind, status, truncated, stored_name, byte_size, created_at) "
            "VALUES (:t, 'contacts', 'ready', false, :s, 40, now())"
        ),
        {"t": test_user.tenant_id, "s": stored_name},
    )
    db_session.commit()
    job_id = db_session.execute(
        text("SELECT id FROM export_jobs WHERE stored_name = :s"), {"s": stored_name}
    ).scalar()

    download = await client.get(
        f"/v1/api/exports/jobs/{job_id}/download", headers=auth_headers
    )
    assert download.status_code == 410, download.text
    assert "expired" in download.json()["detail"]
