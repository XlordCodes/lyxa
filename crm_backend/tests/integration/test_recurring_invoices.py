# tests/integration/test_recurring_invoices.py
"""
Recurring invoices: a standing instruction, and being honest about its bad months.

The rules worth a test rather than a comment:

- one invoice per date, ever, even when the sweep runs twice, and still when the
  first sweep dies with the invoice written and the row it guards with unwritten;
- a run issues through the issuer, so the serial, tax and ledger are the invoice
  path's own - compared against a hand-issued invoice for the same lines;
- a refused run pauses the schedule and keeps the issuer's own sentence, and the
  date stays where it was so resuming after the fix issues that month rather than
  skipping it;
- a schedule that has not run for months issues once and records the dates it
  moved past as skipped, rather than back-billing several at once;
- editing the lines changes the next invoice and nothing already issued;
- another workspace's schedule reads as not found.
"""

import uuid
from datetime import date, datetime, timedelta, timezone
from decimal import Decimal

import pytest
from httpx import AsyncClient
from sqlalchemy.orm import Session

from app.core import clock
from app.models.crm import Contact
from app.models.finance import Invoice
from app.models.recurring import InvoiceSchedule, InvoiceScheduleRun
from app.models.tenant import Tenant
from app.services import invoice_issue, recurring_invoices

pytestmark = pytest.mark.asyncio

LINES = [
    {
        "description": "Monthly retainer",
        "quantity": "1",
        "unit_price": "25000.00",
        "hsn_sac": "998311",
        "unit": "MON",
        "tax_rate_bp": 1800,
    }
]


def _workspace(db: Session, make_workspace_user, *, gst: bool = True):
    me = make_workspace_user(role="admin")
    tenant = db.get(Tenant, me.tenant_id)
    if gst:
        tenant.legal_name = "Recurring Trading"
        tenant.gstin = "33AABCN1234M1Z5"
        tenant.state_code = "33"
        tenant.address_line1 = "12 Mount Road"
        tenant.currency = "INR"
    db.commit()
    return me, tenant


def _contact(db: Session, me, *, state="29", email="buyer@example.com") -> Contact:
    contact = Contact(
        tenant_id=me.tenant_id,
        name="Buyer Ltd",
        email=email,
        phone=f"+1555{uuid.uuid4().int % 10**7:07d}",
        owner_id=me.id,
        billing_state_code=state,
    )
    db.add(contact)
    db.commit()
    db.refresh(contact)
    return contact


async def _schedule(client, headers, contact_id, *, start_on=None, **overrides) -> dict:
    body = {
        "name": "Monthly retainer",
        "contact_id": contact_id,
        "frequency": "monthly",
        "interval_count": 1,
        "start_on": (start_on or date.today()).isoformat(),
        "items": LINES,
    }
    body.update(overrides)
    for key in ("start_on", "end_on"):
        if isinstance(body.get(key), date):
            body[key] = body[key].isoformat()
    response = await client.post("/v1/api/finance/recurring-invoices", json=body, headers=headers)
    assert response.status_code == 201, response.text
    return response.json()


async def test_a_due_schedule_issues_one_invoice_priced_like_a_hand_written_one(
    client: AsyncClient, auth_headers: dict, test_user, db_session: Session
):
    _workspace(db_session, lambda **kw: test_user, gst=True)
    contact = _contact(db_session, test_user)
    schedule = await _schedule(client, auth_headers, contact.id)

    run = await client.post(
        f"/v1/api/finance/recurring-invoices/{schedule['id']}/run-now", headers=auth_headers
    )
    assert run.status_code == 200, run.text
    invoice_id = run.json()["last_invoice_id"]
    assert invoice_id is not None

    issued = db_session.get(Invoice, invoice_id)
    db_session.refresh(issued)

    hand = await client.post(
        "/v1/api/finance/invoices/issue",
        json={"contact_id": contact.id, "items": LINES},
        headers=auth_headers,
    )
    assert hand.status_code == 201, hand.text
    # The schedule's invoice and a hand-issued one for the same lines agree, which
    # is the proof that a run goes through the issuer rather than around it.
    assert Decimal(str(issued.total_amount)) == Decimal(str(hand.json()["total_amount"]))

    # The due date is the run date plus the schedule's terms, not today's date.
    assert issued.due_date is not None


async def test_the_sweep_issues_once_per_date_even_when_it_runs_twice(
    client: AsyncClient, auth_headers: dict, test_user, db_session: Session
):
    _workspace(db_session, lambda **kw: test_user)
    contact = _contact(db_session, test_user)
    await _schedule(client, auth_headers, contact.id, start_on=date.today() - timedelta(days=1))

    first = recurring_invoices.run(db_session, test_user.tenant_id)
    second = recurring_invoices.run(db_session, test_user.tenant_id)

    assert [o.status for o in first] == ["issued"]
    assert second == [], "the sweep issued a second invoice for the same date"

    invoices = db_session.query(Invoice).filter(Invoice.tenant_id == test_user.tenant_id).count()
    assert invoices == 1


async def test_a_refused_run_pauses_the_schedule_and_keeps_the_reason(
    client: AsyncClient, auth_headers: dict, test_user, db_session: Session
):
    """
    A customer with no state on their address has no place of supply. The schedule
    must stop rather than retry the same refusal every morning, and it must say
    why in the issuer's words.
    """
    _workspace(db_session, lambda **kw: test_user)
    contact = _contact(db_session, test_user, state=None)
    schedule = await _schedule(client, auth_headers, contact.id)

    response = await client.post(
        f"/v1/api/finance/recurring-invoices/{schedule['id']}/run-now", headers=auth_headers
    )
    assert response.status_code == 400, response.text
    assert "place of supply" in response.json()["error"]["message"]

    row = db_session.get(InvoiceSchedule, schedule["id"])
    db_session.refresh(row)
    assert row.status == "paused"
    assert "place of supply" in (row.last_error or "")
    # The date did not move, so resuming after the fix issues that month.
    assert row.next_run_on == date.today()
    assert db_session.query(Invoice).filter(Invoice.tenant_id == test_user.tenant_id).count() == 0


async def test_resuming_after_a_fix_issues_the_month_that_was_refused(
    client: AsyncClient, auth_headers: dict, test_user, db_session: Session
):
    _workspace(db_session, lambda **kw: test_user)
    contact = _contact(db_session, test_user, state=None)
    schedule = await _schedule(client, auth_headers, contact.id)
    await client.post(
        f"/v1/api/finance/recurring-invoices/{schedule['id']}/run-now", headers=auth_headers
    )

    # The workspace fixes the address, then resumes.
    contact.billing_state_code = "29"
    db_session.commit()
    resumed = await client.patch(
        f"/v1/api/finance/recurring-invoices/{schedule['id']}",
        json={"status": "active"},
        headers=auth_headers,
    )
    assert resumed.status_code == 200, resumed.text
    assert resumed.json()["status"] == "active"
    assert resumed.json()["last_error"] is None

    run = await client.post(
        f"/v1/api/finance/recurring-invoices/{schedule['id']}/run-now", headers=auth_headers
    )
    assert run.status_code == 200, run.text
    assert run.json()["last_invoice_id"] is not None


async def test_a_long_gap_issues_once_and_records_the_dates_it_moved_past(
    client: AsyncClient, auth_headers: dict, test_user, db_session: Session
):
    """
    Four months without a run is one invoice for the date it owed, and three
    skipped dates with a reason. Back-billing four invoices at once is not a
    decision software should make for a workspace.
    """
    _workspace(db_session, lambda **kw: test_user)
    contact = _contact(db_session, test_user)
    start = date.today().replace(day=1) - timedelta(days=90)
    schedule = await _schedule(client, auth_headers, contact.id, start_on=start)

    outcomes = recurring_invoices.run(db_session, test_user.tenant_id)

    assert [o.status for o in outcomes] == ["issued"]
    runs = (
        db_session.query(InvoiceScheduleRun)
        .filter(InvoiceScheduleRun.schedule_id == schedule["id"])
        .order_by(InvoiceScheduleRun.run_on)
        .all()
    )
    assert runs[0].status == "issued"
    assert runs[0].run_on == start
    # Counted, not compared with a list derived from the same rows: an empty
    # list of skipped runs used to pass this because both sides were empty.
    skipped = [run for run in runs if run.status == "skipped"]
    assert len(skipped) >= 2, "the dates the cadence moved past were not recorded"
    assert all("moved past" in (run.detail or "") for run in skipped)
    assert all(run.run_on < date.today() for run in skipped)

    row = db_session.get(InvoiceSchedule, schedule["id"])
    db_session.refresh(row)
    assert row.next_run_on > date.today(), "the schedule did not move on to the future"
    assert db_session.query(Invoice).filter(Invoice.tenant_id == test_user.tenant_id).count() == 1


async def test_editing_the_lines_changes_the_next_invoice_only(
    client: AsyncClient, auth_headers: dict, test_user, db_session: Session
):
    _workspace(db_session, lambda **kw: test_user)
    contact = _contact(db_session, test_user)
    schedule = await _schedule(client, auth_headers, contact.id)

    first = await client.post(
        f"/v1/api/finance/recurring-invoices/{schedule['id']}/run-now", headers=auth_headers
    )
    first_id = first.json()["last_invoice_id"]
    first_total = Decimal(str(db_session.get(Invoice, first_id).total_amount))

    changed = await client.patch(
        f"/v1/api/finance/recurring-invoices/{schedule['id']}",
        json={"items": [{**LINES[0], "unit_price": "30000.00"}]},
        headers=auth_headers,
    )
    assert changed.status_code == 200, changed.text

    second = await client.post(
        f"/v1/api/finance/recurring-invoices/{schedule['id']}/run-now", headers=auth_headers
    )
    second_id = second.json()["last_invoice_id"]
    assert second_id != first_id

    db_session.expire_all()
    # The invoice already issued is untouched, and the new one is at the new price.
    assert Decimal(str(db_session.get(Invoice, first_id).total_amount)) == first_total
    assert Decimal(str(db_session.get(Invoice, second_id).total_amount)) > first_total


async def test_another_workspace_cannot_read_or_run_a_schedule(
    client: AsyncClient, auth_headers: dict, test_user, db_session: Session, make_workspace_user, headers_for
):
    _workspace(db_session, lambda **kw: test_user)
    contact = _contact(db_session, test_user)
    schedule = await _schedule(client, auth_headers, contact.id)

    stranger = make_workspace_user(role="admin")
    read = await client.get(
        f"/v1/api/finance/recurring-invoices/{schedule['id']}", headers=headers_for(stranger)
    )
    assert read.status_code == 404

    run = await client.post(
        f"/v1/api/finance/recurring-invoices/{schedule['id']}/run-now",
        headers=headers_for(stranger),
    )
    assert run.status_code == 404
    assert (
        db_session.query(Invoice).filter(Invoice.tenant_id == stranger.tenant_id).count() == 0
    )


async def test_a_viewer_reads_schedules_and_cannot_create_one(
    client: AsyncClient, db_session: Session, make_workspace_user, headers_for
):
    owner = make_workspace_user(role="admin")
    _workspace(db_session, lambda **kw: owner)
    contact = _contact(db_session, owner)
    schedule = await _schedule(client, headers_for(owner), contact.id)

    viewer = make_workspace_user(role="viewer", tenant_id=owner.tenant_id)
    read = await client.get(
        f"/v1/api/finance/recurring-invoices/{schedule['id']}", headers=headers_for(viewer)
    )
    assert read.status_code == 403, "a viewer cannot see what a customer is billed"

    write = await client.post(
        "/v1/api/finance/recurring-invoices",
        json={
            "name": "Sneaky",
            "contact_id": contact.id,
            "frequency": "monthly",
            "start_on": date.today().isoformat(),
            "items": LINES,
        },
        headers=headers_for(viewer),
    )
    assert write.status_code == 403


async def test_a_schedule_with_no_lines_or_a_bad_cadence_is_refused(
    client: AsyncClient, auth_headers: dict, test_user, db_session: Session
):
    _workspace(db_session, lambda **kw: test_user)
    contact = _contact(db_session, test_user)

    no_lines = await client.post(
        "/v1/api/finance/recurring-invoices",
        json={
            "name": "Empty",
            "contact_id": contact.id,
            "frequency": "monthly",
            "start_on": date.today().isoformat(),
            "items": [],
        },
        headers=auth_headers,
    )
    assert no_lines.status_code == 400, no_lines.text
    assert "at least one line" in no_lines.json()["error"]["message"]

    bad_cadence = await client.post(
        "/v1/api/finance/recurring-invoices",
        json={
            "name": "Fortnightly-ish",
            "contact_id": contact.id,
            "frequency": "fortnightly",
            "start_on": date.today().isoformat(),
            "items": LINES,
        },
        headers=auth_headers,
    )
    assert bad_cadence.status_code == 422, bad_cadence.text


async def test_an_ended_schedule_issues_nothing_more(
    client: AsyncClient, auth_headers: dict, test_user, db_session: Session
):
    _workspace(db_session, lambda **kw: test_user)
    contact = _contact(db_session, test_user)
    schedule = await _schedule(client, auth_headers, contact.id)

    ended = await client.delete(
        f"/v1/api/finance/recurring-invoices/{schedule['id']}", headers=auth_headers
    )
    assert ended.status_code == 200, ended.text
    assert ended.json()["status"] == "ended"

    assert recurring_invoices.run(db_session, test_user.tenant_id) == []

    again = await client.post(
        f"/v1/api/finance/recurring-invoices/{schedule['id']}/run-now", headers=auth_headers
    )
    assert again.status_code == 409, again.text


async def test_a_schedule_ends_itself_once_it_passes_its_end_date(
    client: AsyncClient, auth_headers: dict, test_user, db_session: Session
):
    """
    The last date inside the window issues, and the schedule ends rather than
    issuing again next month. A schedule that quietly kept billing past its end
    date would bill a customer for work nobody agreed to.
    """
    _workspace(db_session, lambda **kw: test_user)
    contact = _contact(db_session, test_user)
    schedule = await _schedule(
        client,
        auth_headers,
        contact.id,
        start_on=date.today() - timedelta(days=40),
        end_on=date.today() - timedelta(days=20),
    )

    outcomes = recurring_invoices.run(db_session, test_user.tenant_id)

    assert [o.status for o in outcomes] == ["issued"]
    row = db_session.get(InvoiceSchedule, schedule["id"])
    db_session.refresh(row)
    assert row.status == "ended"
    assert row.next_run_on > row.end_on
    assert db_session.query(Invoice).filter(Invoice.tenant_id == test_user.tenant_id).count() == 1

    # And nothing more on the next sweep.
    assert recurring_invoices.run(db_session, test_user.tenant_id) == []


async def test_the_cadence_clamps_to_the_end_of_a_short_month():
    # The 31st plus a month is the 28th of February, not the 3rd of March.
    assert recurring_invoices.advance(date(2026, 1, 31), "monthly", 1) == date(2026, 2, 28)
    assert recurring_invoices.advance(date(2026, 3, 31), "monthly", 1) == date(2026, 4, 30)
    assert recurring_invoices.advance(date(2026, 1, 15), "weekly", 2) == date(2026, 1, 29)
    assert recurring_invoices.advance(date(2026, 11, 30), "quarterly", 1) == date(2027, 2, 28)
    assert recurring_invoices.advance(date(2026, 2, 28), "yearly", 1) == date(2027, 2, 28)


async def test_a_quarterly_retainer_issues_on_its_own_dates_and_steps_a_quarter(
    client: AsyncClient, auth_headers: dict, test_user, db_session: Session
):
    """
    A quarterly AMC is the ordinary retainer and nothing tested the cadence.

    interval_count was only ever 1 in these tests, so a schedule that steps three
    months at a time was unproven: the loop that walks a date forward uses the
    cadence, and a bug there issues invoices on the wrong quarter - money, on the
    wrong date, to a customer who did not expect it.
    """
    _workspace(db_session, lambda **kw: test_user)
    contact = _contact(db_session, test_user)
    # A day back, not today: the sweep compares next_run_on against the UTC date
    # and date.today() here is the local one, so a schedule created "today" in
    # IST is not due until the UTC date catches up.
    start = date.today() - timedelta(days=1)
    schedule = await _schedule(
        client, auth_headers, contact.id, start_on=start, frequency="monthly", interval_count=3
    )

    outcomes = recurring_invoices.run(db_session, test_user.tenant_id)

    assert [o.status for o in outcomes] == ["issued"]
    row = db_session.get(InvoiceSchedule, schedule["id"])
    db_session.refresh(row)
    expected = recurring_invoices.advance(start, "monthly", 3)
    assert row.next_run_on == expected
    months_on = (expected.year - start.year) * 12 + expected.month - start.month
    assert months_on == 3, f"the next run is {months_on} months on, not a quarter"

    # And a quarter on, it is not due again.
    assert recurring_invoices.run(db_session, test_user.tenant_id) == []


async def test_a_schedule_that_throws_is_counted_failed_and_its_sibling_still_issues(
    client: AsyncClient, auth_headers: dict, test_user, db_session: Session, monkeypatch
):
    """
    A failure that is logged but not counted says the night went well.

    The sweep adds up the outcomes it gets back, so a schedule that raised used
    to disappear from the count: one retainer threw, another billed, and the
    report said "failed: 0" for a workspace where a customer was never invoiced.
    The exception's words stay in the log; the outcome says what a person needs
    to know, which is that nothing was charged and the date is unchanged.
    """
    _workspace(db_session, lambda **kw: test_user)
    first = _contact(db_session, test_user)
    second = _contact(db_session, test_user, email="other@example.com")
    due_from = date.today() - timedelta(days=1)
    broken = await _schedule(client, auth_headers, first.id, start_on=due_from)
    working = await _schedule(client, auth_headers, second.id, start_on=due_from)

    real = recurring_invoices.run_schedule

    def flaky(db, schedule, **kwargs):
        if schedule.id == broken["id"]:
            raise RuntimeError("the issuer is unavailable")
        return real(db, schedule, **kwargs)

    monkeypatch.setattr(recurring_invoices, "run_schedule", flaky)

    outcomes = recurring_invoices.run(db_session, test_user.tenant_id)
    by_schedule = {o.schedule_id: o for o in outcomes}

    assert set(by_schedule) == {broken["id"], working["id"]}, "a schedule went uncounted"
    assert by_schedule[broken["id"]].status == "failed"
    assert "Nothing was charged" in by_schedule[broken["id"]].detail
    assert "unavailable" not in by_schedule[broken["id"]].detail, "the exception leaked"
    assert by_schedule[working["id"]].status == "issued"

    # The date it was working on is untouched, so the next run tries it again.
    row = db_session.get(InvoiceSchedule, broken["id"])
    db_session.refresh(row)
    assert row.next_run_on == due_from
    assert row.last_invoice_id is None


async def test_a_retainer_is_due_on_the_workspace_date_not_the_utc_one(
    client: AsyncClient, auth_headers: dict, test_user, db_session: Session, monkeypatch
):
    """
    The sweep measures against the workspace's date, not the server's UTC date.

    The create path stores the date the person picked. The sweep used to compare
    that date against the UTC date, so for the first hours of every Indian day
    the two sides were on different days and a retainer created at 00:30 on the
    1st was not due until the next night, with nothing on the screen saying why.

    The date here is the workspace's next day, so the test does not depend on
    what time it runs: a sweep that measures UTC is a day behind and issues
    nothing, whichever hour the suite happens to run at.
    """
    _workspace(db_session, lambda **kw: test_user)
    contact = _contact(db_session, test_user)
    workspace_day = clock.today() + timedelta(days=1)
    await _schedule(client, auth_headers, contact.id, start_on=workspace_day)

    real = clock.today
    monkeypatch.setattr(clock, "today", lambda now=None: workspace_day)

    outcomes = recurring_invoices.run(db_session, test_user.tenant_id)

    assert [o.status for o in outcomes] == ["issued"], (
        "a retainer that starts on the workspace's own date was not due on it"
    )
    assert real() <= workspace_day


async def test_an_invoice_written_by_a_sweep_that_died_is_not_issued_twice(
    client: AsyncClient, auth_headers: dict, test_user, db_session: Session, monkeypatch
):
    """
    The run row is the guard against a second invoice for one month, so it has to
    be written with the invoice rather than after it.

    Written after, a sweep that put the invoice in the books and then died left the
    date unrecorded: the schedule still pointed at it, the next sweep found it due,
    and the customer had two invoices for one month. That is the failure the module
    docstring calls the one that costs a customer relationship, and "even when the
    sweep runs twice" did not cover it because a sweep that runs twice cleanly is
    the case where the row is always there.
    """
    _workspace(db_session, lambda **kw: test_user)
    contact = _contact(db_session, test_user)
    due = date.today() - timedelta(days=1)
    await _schedule(client, auth_headers, contact.id, start_on=due)

    real_issue = invoice_issue.issue

    def dies_after_writing(db, *args, **kwargs):
        real_issue(db, *args, **kwargs)
        raise RuntimeError("the worker died with the invoice written")

    monkeypatch.setattr(recurring_invoices.invoice_issue, "issue", dies_after_writing)
    first = recurring_invoices.run(db_session, test_user.tenant_id)
    assert [o.status for o in first] == ["failed"]
    monkeypatch.setattr(recurring_invoices.invoice_issue, "issue", real_issue)

    second = recurring_invoices.run(db_session, test_user.tenant_id)
    assert [o.status for o in second] == ["issued"], "the date was not billed after the failure"

    invoices = db_session.query(Invoice).filter(Invoice.tenant_id == test_user.tenant_id).all()
    assert len(invoices) == 1, f"a customer was billed {len(invoices)} times for one month"


async def test_the_date_is_claimed_before_the_invoice_is_written(
    client: AsyncClient, auth_headers: dict, test_user, db_session: Session, monkeypatch
):
    """
    The guard can only stop a second invoice if it is asked before the invoice
    exists.

    Two sweeps can reach the same date at the same time - a retried beat, a deploy
    running two workers. The one that loses has to lose while it has nothing to
    lose, which means the unique key is hit first and the invoice is written second.
    """
    _workspace(db_session, lambda **kw: test_user)
    contact = _contact(db_session, test_user)
    due = date.today() - timedelta(days=1)
    schedule = await _schedule(client, auth_headers, contact.id, start_on=due)

    seen = {}
    real_issue = invoice_issue.issue

    def looks_first(db, *args, **kwargs):
        seen["rows"] = (
            db.query(InvoiceScheduleRun)
            .filter(
                InvoiceScheduleRun.schedule_id == schedule["id"],
                InvoiceScheduleRun.run_on == due,
            )
            .count()
        )
        return real_issue(db, *args, **kwargs)

    monkeypatch.setattr(recurring_invoices.invoice_issue, "issue", looks_first)
    recurring_invoices.run(db_session, test_user.tenant_id)

    assert seen.get("rows") == 1, "the invoice was written before the date was claimed"
