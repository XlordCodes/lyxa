# tests/integration/test_invoices_page_without_gaps.py
"""
Paging an invoice list where every row shares one created_at.

An import writes a batch of invoices in the same second, so created_at ties are
the normal case rather than a corner. The order was created_at desc, id asc: the
tiebreak ran the other way from the primary sort, and a tie is exactly where a
page boundary lands.

There is no create route for an invoice in this build, so these rows are written
through the service's own path and given the same created_at on purpose. What is
measured is the list: the same sequence on a second pass, no row on two pages,
no row on none, and the boundary between page one and page two carrying the
order through.
"""

import uuid
from datetime import datetime, timezone

import pytest
from sqlalchemy import text

from app.database import SessionLocal

pytestmark = pytest.mark.asyncio

SAME_MOMENT = datetime(2026, 12, 17, 12, 0, tzinfo=timezone.utc)
ROWS = 7
PAGE = 3


@pytest.fixture
def invoice_batch():
    """A workspace with ROWS invoices that all carry the same created_at."""
    suffix = uuid.uuid4().hex[:8]
    with SessionLocal() as db:
        tenant_id = db.execute(
            text("insert into tenants (name, currency) values (:name, 'INR') returning id"),
            {"name": f"Paging {suffix}"},
        ).scalar_one()
        contact_id = db.execute(
            text(
                "insert into contacts (tenant_id, name, email) values (:tenant_id, 'Buyer', :email) "
                "returning id"
            ),
            {"tenant_id": tenant_id, "email": f"paging-{suffix}@example.com"},
        ).scalar_one()
        ids = []
        for index in range(ROWS):
            invoice_id = db.execute(
                text(
                    "insert into invoices (tenant_id, contact_id, total_amount, currency, status, "
                    "invoice_number, financial_year, created_at) values "
                    "(:tenant_id, :contact_id, 100, 'INR', 'issued', :number, '2026-27', :created_at) "
                    "returning id"
                ),
                {
                    "tenant_id": tenant_id,
                    "contact_id": contact_id,
                    "number": f"INV/PAGE/{index:03d}",
                    "created_at": SAME_MOMENT,
                },
            ).scalar_one()
            ids.append(invoice_id)
        db.commit()

    try:
        yield tenant_id, ids
    finally:
        with SessionLocal() as db:
            db.execute(text("delete from invoices where tenant_id = :t"), {"t": tenant_id})
            db.execute(text("delete from contacts where tenant_id = :t"), {"t": tenant_id})
            db.execute(text("delete from tenants where id = :t"), {"t": tenant_id})
            db.commit()


def _page(tenant_id, skip, limit):
    from app.repos.finance_repo import FinanceRepo

    with SessionLocal() as db:
        return [invoice.id for invoice in FinanceRepo(db).list_invoices(tenant_id, skip, limit)]


def test_paging_through_one_timestamp_returns_every_row_once(invoice_batch):
    tenant_id, ids = invoice_batch

    first = _page(tenant_id, 0, PAGE)
    second = _page(tenant_id, PAGE, PAGE)
    third = _page(tenant_id, PAGE * 2, PAGE)
    walked = first + second + third

    assert len(walked) == ROWS, walked
    assert len(set(walked)) == ROWS, f"a row appeared twice: {walked}"
    assert set(walked) == set(ids), (walked, ids)


def test_the_same_page_twice_is_the_same_order(invoice_batch):
    """A list that reshuffles between two identical requests cannot be paged."""
    tenant_id, ids = invoice_batch

    first = _page(tenant_id, 0, ROWS)
    again = _page(tenant_id, 0, ROWS)

    assert first == again, (first, again)
    # Newest first, and the tiebreak agrees: the highest id leads.
    assert first == sorted(ids, reverse=True), first


def test_the_boundary_carries_the_order_across_it(invoice_batch):
    """
    One page and the next are one sequence, not two: the last row of page one
    sorts after the first row of page two.
    """
    tenant_id, ids = invoice_batch

    first = _page(tenant_id, 0, PAGE)
    second = _page(tenant_id, PAGE, PAGE)

    assert max(first) > min(second), (first, second)
    assert first[-1] - 1 == second[0], (first, second)
