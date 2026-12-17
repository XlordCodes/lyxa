# tests/integration/test_invoice_serial_concurrency.py
"""
Two people issuing an invoice at the same instant.

A GST invoice number is a compliance artefact: a duplicate is a wrong document
in a buyer's hands, and a gap is a question from an accountant. So this file
proves the serial is allocated once per issue under real concurrency, and it
proves the harness would notice if it were not.

Why the concurrency happens outside the usual fixtures: the test session holds
one transaction open and the service's own ``commit()`` lands on a savepoint
inside it. Two "concurrent" issues there are one transaction and prove nothing.
These tests therefore seed their workspace with real commits, run each issue on
its own connection in its own thread, and clean up afterwards.

The negative control matters as much as the positive one. A concurrency test
that cannot fail is a test that proves nothing, so the same harness is run
against a max-plus-one allocator - read the highest number, add one, write it -
and must produce duplicates or unique violations. If that control ever passes
cleanly, the harness has stopped detecting the race and the first test stops
meaning anything.
"""

import threading
import time
import uuid
from datetime import datetime, timezone
from decimal import Decimal

import pytest
from sqlalchemy import text
from sqlalchemy.exc import IntegrityError

from app.database import SessionLocal
from app.services import invoice_issue
from app.services.invoice_issue import IssueLine

# 14 Dec 2026 falls in the Indian financial year 2026-27.
MOMENT = datetime(2026, 12, 14, 10, 0, tzinfo=timezone.utc)
YEAR = "2026-27"
THREADS = 8


def _lines():
    return [
        IssueLine(
            description="Consulting",
            quantity=Decimal("1"),
            unit_price=Decimal("500.00"),
            hsn_sac="998311",
            unit="HRS",
            tax_rate_bp=1800,
        )
    ]


@pytest.fixture
def issuing_workspace():
    """A workspace and a customer, committed for real so other connections see them."""
    suffix = uuid.uuid4().hex[:8]
    with SessionLocal() as db:
        tenant_id = db.execute(
            text(
                "insert into tenants (name, currency, legal_name, gstin, state_code, "
                "address_line1, city, invoice_series_prefix) values "
                "(:name, 'INR', 'Serial Race Trading', '33AABCN1234M1Z5', '33', "
                "'12 Mount Road', 'Chennai', 'INV') returning id"
            ),
            {"name": f"Serial Race {suffix}"},
        ).scalar_one()
        role_id = db.execute(
            text(
                "insert into roles (name, description) values (:name, 'serial race') "
                "returning id"
            ),
            {"name": f"race-{suffix}"},
        ).scalar_one()
        user_id = db.execute(
            text(
                "insert into users (email, hashed_password, tenant_id, role_id) values "
                "(:email, 'x', :tenant_id, :role_id) returning id"
            ),
            {"email": f"race-{suffix}@example.com", "tenant_id": tenant_id, "role_id": role_id},
        ).scalar_one()
        contact_id = db.execute(
            text(
                "insert into contacts (tenant_id, name, phone, owner_id, "
                "billing_state_code, billing_address) values "
                "(:tenant_id, 'Race Buyer', :phone, :owner_id, '29', '4 Residency Road') "
                "returning id"
            ),
            {
                "tenant_id": tenant_id,
                "phone": f"+9190000{suffix[:5]}",
                "owner_id": user_id,
            },
        ).scalar_one()
        db.commit()

    try:
        yield tenant_id, contact_id
    finally:
        with SessionLocal() as db:
            db.execute(
                text(
                    "delete from ledger_entries where tenant_id = :tenant_id"
                ),
                {"tenant_id": tenant_id},
            )
            db.execute(
                text(
                    "delete from invoice_items where invoice_id in "
                    "(select id from invoices where tenant_id = :tenant_id)"
                ),
                {"tenant_id": tenant_id},
            )
            db.execute(text("delete from invoices where tenant_id = :tenant_id"), {"tenant_id": tenant_id})
            db.execute(text("delete from contacts where tenant_id = :tenant_id"), {"tenant_id": tenant_id})
            db.execute(text("delete from users where tenant_id = :tenant_id"), {"tenant_id": tenant_id})
            db.execute(text("delete from roles where id = :role_id"), {"role_id": role_id})
            db.execute(text("delete from tenants where id = :tenant_id"), {"tenant_id": tenant_id})
            db.commit()


def _issue_together(tenant_id, contact_id, count):
    """
    Fire `count` issues at the same moment, one connection each.

    The barrier is what makes them simultaneous rather than sequential: every
    thread waits until all of them are ready, then they all enter the service.
    """
    barrier = threading.Barrier(count)
    results = [None] * count

    def run(index):
        session = SessionLocal()
        try:
            barrier.wait(timeout=20)
            invoice = invoice_issue.issue(
                session, tenant_id, contact_id, _lines(), now=MOMENT
            )
            results[index] = invoice.invoice_number
        except Exception as exc:  # recorded, then asserted on by the caller
            results[index] = exc
        finally:
            session.close()

    threads = [threading.Thread(target=run, args=(index,)) for index in range(count)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join(timeout=60)
    return results


def _numbers(results):
    return sorted(result for result in results if isinstance(result, str))


def _failures(results):
    return [result for result in results if isinstance(result, Exception)]


def test_simultaneous_issues_get_each_serial_once(issuing_workspace):
    """Eight issues at the same instant: eight distinct, consecutive numbers."""
    tenant_id, contact_id = issuing_workspace

    results = _issue_together(tenant_id, contact_id, THREADS)

    assert not _failures(results), _failures(results)
    numbers = _numbers(results)
    assert len(numbers) == THREADS
    assert len(set(numbers)) == THREADS, numbers
    assert numbers == [f"INV/{YEAR}/{serial:04d}" for serial in range(1, THREADS + 1)], numbers


def test_the_harness_catches_a_max_plus_one_allocator(issuing_workspace, monkeypatch):
    """
    The same harness against the allocator this could have been.

    Read the highest number, add one, write it. The sleep is the window every
    read-then-write has; without a window a race is a matter of luck rather than
    of code. Under the harness this must collide - duplicates, or unique
    violations from the index - or the test above proves nothing.
    """
    tenant_id, contact_id = issuing_workspace

    def max_plus_one(db, tenant):
        highest = db.execute(
            text(
                "select coalesce(max(cast(right(invoice_number, 4) as integer)), 0) "
                "from invoices where tenant_id = :tenant_id"
            ),
            {"tenant_id": tenant.id},
        ).scalar_one()
        time.sleep(0.05)
        return int(highest) + 1

    monkeypatch.setattr(invoice_issue, "_next_serial", max_plus_one)

    results = _issue_together(tenant_id, contact_id, 4)

    numbers = _numbers(results)
    assert _failures(results) or len(set(numbers)) < len(numbers), (
        "a max-plus-one allocator came through the harness without a collision, "
        f"so the harness no longer detects the race: {numbers}"
    )


def test_the_database_refuses_a_duplicate_number(issuing_workspace):
    """
    The unique index is real, not a claim in a docstring.

    Whatever the application does, two invoices in one workspace, one financial
    year and one number cannot both exist.
    """
    tenant_id, contact_id = issuing_workspace
    with SessionLocal() as db:
        first = invoice_issue.issue(db, tenant_id, contact_id, _lines(), now=MOMENT)
        first_id = first.id
        first_number = first.invoice_number

    with SessionLocal() as db:
        with pytest.raises(IntegrityError):
            db.execute(
                text(
                    "insert into invoices (tenant_id, contact_id, total_amount, currency, "
                    "status, invoice_number, financial_year, issued_at) "
                    "select tenant_id, contact_id, total_amount, currency, status, "
                    "invoice_number, financial_year, issued_at from invoices where id = :id"
                ),
                {"id": first_id},
            )
            db.flush()
        db.rollback()

    with SessionLocal() as db:
        # Scoped to this test's own workspace. Counting every row with this
        # number counted whatever an earlier run of this file left behind in a
        # shared database, and reported it as this run's duplicate: the suite
        # then failed on the second run against one database, looking exactly
        # like the code had broken.
        count = db.execute(
            text(
                "select count(*) from invoices where invoice_number = :number "
                "and tenant_id = :tenant"
            ),
            {"number": first_number, "tenant": tenant_id},
        ).scalar_one()
    assert count == 1


def test_a_rolled_back_issue_burns_no_number(issuing_workspace, monkeypatch):
    """
    A failure after the serial is taken rolls the counter back with it.

    The number was never printed on anything, so the next issue takes it rather
    than skipping it: no gap, and no number reused that a buyer has seen. This
    is the behaviour an accountant will ask about, so it is pinned here.
    """
    tenant_id, contact_id = issuing_workspace

    from app.repos import finance_repo

    def explode(self, **kwargs):
        raise RuntimeError("the ledger write failed")

    monkeypatch.setattr(finance_repo.FinanceRepo, "add_ledger_entry", explode)
    session = SessionLocal()
    try:
        with pytest.raises(RuntimeError):
            invoice_issue.issue(session, tenant_id, contact_id, _lines(), now=MOMENT)
        session.rollback()
    finally:
        session.close()
    monkeypatch.undo()

    with SessionLocal() as db:
        written = db.execute(
            text("select count(*) from invoices where tenant_id = :tenant_id"),
            {"tenant_id": tenant_id},
        ).scalar_one()
        assert written == 0

    with SessionLocal() as db:
        invoice = invoice_issue.issue(db, tenant_id, contact_id, _lines(), now=MOMENT)
        assert invoice.invoice_number == f"INV/{YEAR}/0001", invoice.invoice_number
