# tests/integration/test_export_pagination_scale.py
"""
An export pages by offset, so the order it pages in has to be a total order.

A CSV import writes thousands of rows in one transaction and they all carry the
same `created_at`. Ordering by that column alone leaves ties, and a tie has no
order: the database is free to return the same row on two pages and a different
row on neither. At a hundred rows nobody notices; at fifty thousand the export a
customer takes on the way out is missing rows and repeating others.

These tests build a workspace with more rows than one page and page through it
exactly the way the export does.
"""

from datetime import datetime, timezone

import pytest

from app.models.crm import Deal, Lead
from app.repos.deal_repo import DealRepo
from app.repos.lead_repo import LeadRepo
from tests.stages import stage_id_for

pytestmark = pytest.mark.asyncio

PAGE = 500
ROWS = 1200


def _leads(db, tenant_id, owner_id, count):
    moment = datetime(2026, 12, 13, 10, 0, tzinfo=timezone.utc)
    db.bulk_save_objects(
        [
            Lead(
                tenant_id=tenant_id,
                owner_id=owner_id,
                name=f"Imported {index}",
                email=f"imported{index}@example.com",
                created_at=moment,
            )
            for index in range(count)
        ]
    )
    db.commit()
    # An UPDATE moves a row to the end of the heap, so the physical order no
    # longer matches the id order. Without a tiebreaker the paged read is then
    # free to repeat one row and skip another.
    db.execute(Lead.__table__.update().values(status="new"))
    db.commit()


def _deals(db, tenant_id, lead_id, count):
    moment = datetime(2026, 12, 13, 10, 0, tzinfo=timezone.utc)
    db.bulk_save_objects(
        [
            Deal(
                tenant_id=tenant_id,
                lead_id=lead_id,
                value_cents=1000 + index,
                stage_id=stage_id_for(db, tenant_id, "new"),
                created_at=moment,
            )
            for index in range(count)
        ]
    )
    db.commit()
    db.execute(
        Deal.__table__.update().values(stage_id=stage_id_for(db, tenant_id, "new"))
    )
    db.commit()


def _paged(fetch):
    seen = []
    skip = 0
    while True:
        page = fetch(skip, PAGE)
        if not page:
            break
        seen.extend(page)
        if len(page) < PAGE:
            break
        skip += PAGE
    return seen


def test_paging_leads_returns_every_row_exactly_once(db_session, make_workspace_user):
    me = make_workspace_user()
    _leads(db_session, me.tenant_id, me.id, ROWS)

    repo = LeadRepo(db_session)
    seen = _paged(lambda skip, limit: repo.list_all(tenant_id=me.tenant_id, skip=skip, limit=limit))

    ids = [row.id for row in seen]
    assert len(ids) == ROWS, f"paged {len(ids)} rows of {ROWS}"
    assert len(set(ids)) == ROWS, "a row came back on two pages"


def test_paging_deals_returns_every_row_exactly_once(db_session, make_workspace_user):
    me = make_workspace_user()
    lead = Lead(tenant_id=me.tenant_id, owner_id=me.id, name="Buyer")
    db_session.add(lead)
    db_session.commit()
    db_session.refresh(lead)
    _deals(db_session, me.tenant_id, lead.id, ROWS)

    repo = DealRepo(db_session)
    seen = _paged(lambda skip, limit: repo.list_all(tenant_id=me.tenant_id, skip=skip, limit=limit))

    ids = [row.id for row in seen]
    assert len(ids) == ROWS, f"paged {len(ids)} rows of {ROWS}"
    assert len(set(ids)) == ROWS, "a row came back on two pages"
