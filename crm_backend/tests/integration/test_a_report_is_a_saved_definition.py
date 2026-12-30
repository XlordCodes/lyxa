# tests/integration/test_a_report_is_a_saved_definition.py
"""
A report is a saved definition over a closed registry, not a query surface.

The queue said it plainly: the fixed reports answer the common questions and the
odd one has no answer. The risk in fixing that is obvious - a builder that lets a
caller name any table or column is an injection surface and a cross-tenant leak
waiting to happen. So the tests below are mostly about what the builder refuses,
and about the two things it must always do: scope to the caller's workspace, and
re-validate a saved report every time it runs.
"""

import uuid
from datetime import datetime, timedelta, timezone

import pytest

from app.models.crm import Contact, Deal
from app.services.report_builder import ReportService

pytestmark = pytest.mark.asyncio


def _contact(db, user, name="Report Co") -> Contact:
    contact = Contact(
        tenant_id=user.tenant_id,
        name=f"{name} {uuid.uuid4().hex[:4]}",
        phone=f"+1555{uuid.uuid4().int % 10**7:07d}",
        owner_id=user.id,
    )
    db.add(contact)
    db.commit()
    db.refresh(contact)
    return contact


def _deal(db, user, contact, value_cents=250000):
    from app.services import deal_stages

    stage = deal_stages.stage_named(db, user.tenant_id, "new") or deal_stages.default_stage(
        db, user.tenant_id
    )
    assert stage is not None, "the workspace has no stage to put a deal in"
    stage_id = stage.id
    deal = Deal(
        tenant_id=user.tenant_id,
        contact_id=contact.id,
        value_cents=value_cents,
        stage_id=stage_id,
        seller_id=user.id,
    )
    db.add(deal)
    db.commit()
    db.refresh(deal)
    return deal


async def test_the_registry_is_what_a_screen_builds_from(client, db_session, make_workspace_user, headers_for):
    me = make_workspace_user()
    headers = headers_for(me)
    datasets = await client.get("/v1/api/reports/datasets", headers=headers)
    assert datasets.status_code == 200, datasets.text
    keys = [row["key"] for row in datasets.json()]
    assert "deals" in keys and "invoices" in keys and "payments" in keys
    deals = next(row for row in datasets.json() if row["key"] == "deals")
    column_keys = [column["key"] for column in deals["columns"]]
    assert "value_cents" in column_keys
    # The plumbing is not reportable: no id, no tenant.
    assert "id" not in column_keys and "tenant_id" not in column_keys


async def test_a_report_runs_over_this_workspace_and_nothing_else(
    client, db_session, make_workspace_user, headers_for
):
    me = make_workspace_user()
    mine = _contact(db_session, me)
    _deal(db_session, me, mine, 250000)

    stranger = make_workspace_user()
    theirs = _contact(db_session, stranger, name="Other Co")
    _deal(db_session, stranger, theirs, 900000)

    headers = headers_for(me)
    created = await client.post(
        "/v1/api/reports",
        json={"name": "My deals", "dataset": "deals", "columns": ["value_cents"]},
        headers=headers,
    )
    assert created.status_code == 201, created.text

    run = await client.get(f"/v1/api/reports/{created.json()['id']}/rows", headers=headers)
    assert run.status_code == 200, run.text
    values = [row[0] for row in run.json()["rows"]]
    assert values == [250000], f"a report with no filters answered with {values}"


async def test_a_grouped_report_sums_the_currency_column(
    client, db_session, make_workspace_user, headers_for
):
    me = make_workspace_user()
    contact = _contact(db_session, me)
    _deal(db_session, me, contact, 100000)
    _deal(db_session, me, contact, 150000)

    headers = headers_for(me)
    created = await client.post(
        "/v1/api/reports",
        json={
            "name": "Deals by seller",
            "dataset": "deals",
            "columns": ["seller_id", "value_cents"],
            "group_by": ["seller_id"],
        },
        headers=headers,
    )
    assert created.status_code == 201, created.text
    run = await client.get(f"/v1/api/reports/{created.json()['id']}/rows", headers=headers)
    assert run.status_code == 200, run.text
    body = run.json()
    assert body["header"] == ["seller_id", "sum_value_cents", "count"]
    # A summed money column arrives as a string, deliberately: a Decimal on the
    # wire stays exact, and the screen's money helper takes a number or a string.
    assert int(body["rows"][0][1]) == 250000
    assert body["rows"][0][2] == 2


async def test_an_unknown_column_is_refused_by_name(
    client, db_session, make_workspace_user, headers_for
):
    me = make_workspace_user()
    headers = headers_for(me)
    refused = await client.post(
        "/v1/api/reports",
        json={"name": "Bad", "dataset": "deals", "columns": ["tenant_id"]},
        headers=headers,
    )
    assert refused.status_code == 400, refused.text
    assert "tenant_id" in refused.text, refused.text

    # A column that exists, but on another dataset, is refused the same way.
    wrong_dataset = await client.post(
        "/v1/api/reports",
        json={"name": "Bad two", "dataset": "deals", "columns": ["invoice_number"]},
        headers=headers,
    )
    assert wrong_dataset.status_code == 400
    assert "invoice_number" in wrong_dataset.text


async def test_a_filter_on_a_column_that_does_not_offer_that_operation_is_refused(
    client, db_session, make_workspace_user, headers_for
):
    me = make_workspace_user()
    headers = headers_for(me)
    refused = await client.post(
        "/v1/api/reports",
        json={
            "name": "Bad filter",
            "dataset": "deals",
            "columns": ["value_cents"],
            "filters": [{"column": "value_cents", "op": "contains", "value": "12"}],
        },
        headers=headers,
    )
    assert refused.status_code == 400, refused.text
    assert "between" in refused.text.lower(), refused.text


async def test_a_saved_report_is_validated_again_when_it_runs(
    client, db_session, make_workspace_user, headers_for
):
    """A definition saved before a column was removed is refused, not half-run."""
    me = make_workspace_user()
    contact = _contact(db_session, me)
    _deal(db_session, me, contact, 50000)

    headers = headers_for(me)
    created = await client.post(
        "/v1/api/reports",
        json={"name": "Later", "dataset": "deals", "columns": ["value_cents"]},
        headers=headers,
    )
    assert created.status_code == 201, created.text
    report_id = created.json()["id"]

    # Somebody edits the saved definition to name a column that is not there.
    from app.models.report import Report

    db_session.expire_all()
    stored = db_session.query(Report).filter(Report.id == report_id).one()
    stored.columns = ["value_cents", "secret_column"]
    db_session.commit()

    run = await client.get(f"/v1/api/reports/{report_id}/rows", headers=headers)
    assert run.status_code == 400, run.text
    assert "secret_column" in run.text


async def test_another_workspace_cannot_run_or_delete_a_report(
    client, db_session, make_workspace_user, headers_for
):
    me = make_workspace_user()
    headers = headers_for(me)
    created = await client.post(
        "/v1/api/reports",
        json={"name": "Mine", "dataset": "deals", "columns": ["value_cents"]},
        headers=headers,
    )
    report_id = created.json()["id"]

    stranger = make_workspace_user()
    their_headers = headers_for(stranger)
    # 404, not 400: another workspace's id must look like one that never existed.
    assert (await client.get(f"/v1/api/reports/{report_id}/rows", headers=their_headers)).status_code == 404
    assert (await client.delete(f"/v1/api/reports/{report_id}", headers=their_headers)).status_code == 404
    # And the owner's report is still there.
    assert (await client.get(f"/v1/api/reports/{report_id}/rows", headers=headers)).status_code == 200


async def test_the_export_is_a_csv_with_the_same_header(
    client, db_session, make_workspace_user, headers_for
):
    me = make_workspace_user()
    contact = _contact(db_session, me)
    _deal(db_session, me, contact, 123400)

    headers = headers_for(me)
    created = await client.post(
        "/v1/api/reports",
        json={"name": "Export me", "dataset": "deals", "columns": ["value_cents"]},
        headers=headers,
    )
    report_id = created.json()["id"]
    exported = await client.get(f"/v1/api/reports/{report_id}/export", headers=headers)
    assert exported.status_code == 200, exported.text
    assert exported.headers["content-type"].startswith("text/csv")
    lines = exported.text.strip().splitlines()
    assert lines[0] == "value_cents"
    assert int(lines[1]) == 123400


async def test_a_viewer_may_read_a_report_and_may_not_write_one(
    client, db_session, make_workspace_user, headers_for
):
    """
    A report is a read. Every other read route in the product answers
    `require_viewer`, and a report over invoices shows nothing a viewer cannot
    already open one invoice at a time - so the reads follow that rule and the
    writes stay with `require_member`. Building, running and downloading are all
    reads; only saving and deleting are not.
    """
    admin = make_workspace_user()
    viewer = make_workspace_user(role="viewer", tenant_id=admin.tenant_id)
    contact = _contact(db_session, admin)
    _deal(db_session, admin, contact, 432100)

    created = await client.post(
        "/v1/api/reports",
        json={"name": "Readable", "dataset": "deals", "columns": ["value_cents"]},
        headers=headers_for(admin),
    )
    assert created.status_code == 201, created.text
    report_id = created.json()["id"]

    seen = headers_for(viewer)
    assert (await client.get("/v1/api/reports/datasets", headers=seen)).status_code == 200
    listed = await client.get("/v1/api/reports", headers=seen)
    assert listed.status_code == 200, listed.text
    assert [entry["id"] for entry in listed.json()] == [report_id]
    assert (await client.get(f"/v1/api/reports/{report_id}/rows", headers=seen)).status_code == 200
    assert (await client.get(f"/v1/api/reports/{report_id}/export", headers=seen)).status_code == 200

    # And the two writes are still a member's.
    made = await client.post(
        "/v1/api/reports",
        json={"name": "Not yours to save", "dataset": "deals", "columns": ["value_cents"]},
        headers=seen,
    )
    assert made.status_code == 403, made.text
    assert (await client.delete(f"/v1/api/reports/{report_id}", headers=seen)).status_code == 403
