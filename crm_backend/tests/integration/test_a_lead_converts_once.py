# tests/integration/test_a_lead_converts_once.py
"""
One lead, one deal - under two conversions arriving at the same instant.

Converting was guarded by a read-then-check: read the lead, if it says converted
refuse, otherwise create a deal and write "converted". Two requests arriving
together both read "new" and both created a deal. Sequentially the second was
refused, so the check existed and lost the race.

The guarantee is now the database: a unique constraint on deals.lead_id, with the
row lock taken before the check so the second request usually sees "converted"
and gets the sentence rather than the constraint.

These tests commit for real and run each conversion on its own connection in its
own thread, because the usual fixture shares one transaction with the app and two
"concurrent" conversions there are one transaction and prove nothing.
"""

import threading
import uuid

import pytest
from sqlalchemy import text

from app.core.errors import Refusal
from app.database import SessionLocal
from app.services.lead_service import LeadService

pytestmark = pytest.mark.asyncio


@pytest.fixture
def convertible_lead():
    """A workspace, a user and one lead, committed so other connections see them."""
    suffix = uuid.uuid4().hex[:8]
    with SessionLocal() as db:
        tenant_id = db.execute(
            text("insert into tenants (name, currency) values (:name, 'INR') returning id"),
            {"name": f"Convert Race {suffix}"},
        ).scalar_one()
        role_id = db.execute(
            text("insert into roles (name, description) values (:name, 'convert race') returning id"),
            {"name": f"convert-race-{suffix}"},
        ).scalar_one()
        user_id = db.execute(
            text(
                "insert into users (email, hashed_password, tenant_id, role_id) values "
                "(:email, 'x', :tenant_id, :role_id) returning id"
            ),
            {"email": f"convert-{suffix}@example.com", "tenant_id": tenant_id, "role_id": role_id},
        ).scalar_one()
        lead_id = db.execute(
            text(
                "insert into leads (tenant_id, name, email, status, owner_id) values "
                "(:tenant_id, 'Race Buyer', :email, 'new', :owner_id) returning id"
            ),
            {"tenant_id": tenant_id, "email": f"buyer-{suffix}@example.com", "owner_id": user_id},
        ).scalar_one()
        db.commit()

    try:
        yield tenant_id, lead_id, user_id
    finally:
        with SessionLocal() as db:
            db.execute(text("delete from deals where tenant_id = :tenant_id"), {"tenant_id": tenant_id})
            db.execute(text("delete from audit_logs where tenant_id = :tenant_id"), {"tenant_id": tenant_id})
            db.execute(text("delete from leads where tenant_id = :tenant_id"), {"tenant_id": tenant_id})
            db.execute(text("delete from users where tenant_id = :tenant_id"), {"tenant_id": tenant_id})
            db.execute(text("delete from roles where id = :role_id"), {"role_id": role_id})
            db.execute(text("delete from tenants where id = :tenant_id"), {"tenant_id": tenant_id})
            db.commit()


def _convert_together(tenant_id, lead_id, seller_id, count=2):
    """Fire `count` conversions at the same moment, one connection each."""
    barrier = threading.Barrier(count)
    outcomes = [None] * count

    def run(index):
        session = SessionLocal()
        try:
            barrier.wait(timeout=20)
            deal = LeadService(session).promote_to_deal(
                tenant_id=tenant_id, lead_id=lead_id, value_cents=100, seller_id=seller_id
            )
            outcomes[index] = ("created", deal.id)
        except Refusal as refusal:
            outcomes[index] = ("refused", str(refusal))
        except Exception as error:  # noqa: BLE001 - the test reports what it got
            outcomes[index] = ("error", f"{type(error).__name__}: {error}")
        finally:
            session.close()

    threads = [threading.Thread(target=run, args=(index,)) for index in range(count)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join(timeout=30)
    return outcomes


def test_two_conversions_at_once_leave_one_deal(convertible_lead):
    tenant_id, lead_id, seller_id = convertible_lead

    outcomes = _convert_together(tenant_id, lead_id, seller_id)

    created = [outcome for outcome in outcomes if outcome[0] == "created"]
    assert len(created) == 1, f"expected one deal to be created, got {outcomes}"
    assert all(outcome[0] in ("created", "refused") for outcome in outcomes), outcomes

    with SessionLocal() as db:
        deals = db.execute(
            text("select count(*) from deals where lead_id = :lead_id"), {"lead_id": lead_id}
        ).scalar_one()
        status = db.execute(
            text("select status from leads where id = :lead_id"), {"lead_id": lead_id}
        ).scalar_one()
    assert deals == 1, f"one lead ended up with {deals} deals: {outcomes}"
    assert status == "converted"


def test_the_refusal_is_the_sentence_not_a_database_error(convertible_lead):
    """The second request hears the same thing the sequential path says."""
    tenant_id, lead_id, seller_id = convertible_lead

    outcomes = _convert_together(tenant_id, lead_id, seller_id)

    refusals = [outcome for outcome in outcomes if outcome[0] == "refused"]
    assert refusals, f"nobody was refused: {outcomes}"
    assert "already been converted" in refusals[0][1], refusals
    assert not [outcome for outcome in outcomes if outcome[0] == "error"], outcomes


async def test_the_database_refuses_a_second_conversion_deal(db_session):
    """
    The guarantee is a partial unique index: one conversion deal per lead. It is
    deliberately not a constraint on lead_id, because a lead may have other deals.
    """
    row = db_session.execute(
        text(
            "select indexdef from pg_indexes where tablename = 'deals' "
            "and indexname = 'uq_deals_converted_lead'"
        )
    ).first()
    assert row is not None, "deals has no partial unique index on the conversion deal: the race is back"
    assert "UNIQUE" in row[0].upper()
    assert "converted_from_lead" in row[0], row[0]


async def test_a_lead_may_still_have_other_deals(client, auth_headers):
    """
    The product rule is one conversion per lead, not one deal per lead: the
    pipeline opens deals on a lead that already has one, and a constraint on
    lead_id would have forbidden that.
    """
    lead = (await client.post("/v1/api/leads/", json={"name": "Two Deals"}, headers=auth_headers)).json()
    converted = await client.post(
        f"/v1/api/leads/{lead['id']}/convert", params={"value_cents": 500}, headers=auth_headers
    )
    assert converted.status_code == 200, converted.text

    second = await client.post(
        "/v1/api/deals/",
        json={"lead_id": lead["id"], "value_cents": 900, "stage": "new"},
        headers=auth_headers,
    )
    assert second.status_code in (200, 201), f"{second.status_code} {second.text}"
    assert second.json()["id"] != converted.json()["id"]


async def test_a_value_too_large_for_the_column_is_a_refusal_not_a_500(client, auth_headers):
    """
    deals.value_cents is a bigint. A value beyond it used to answer 500 with
    NumericValueOutOfRange, which reads as the product breaking rather than the
    number being wrong.
    """
    created = await client.post("/v1/api/leads/", json={"name": "Big Deal"}, headers=auth_headers)
    assert created.status_code in (200, 201), created.text
    lead_id = created.json()["id"]

    too_big = await client.post(
        f"/v1/api/leads/{lead_id}/convert", params={"value_cents": 2**63}, headers=auth_headers
    )
    assert too_big.status_code == 422, f"{too_big.status_code} {too_big.text}"

    # 2**62 is 4.6 quintillion cents: past the old 32-bit column by a wide
    # margin and inside the bigint, so it has to be accepted.
    fits = await client.post(
        f"/v1/api/leads/{lead_id}/convert", params={"value_cents": 2**62}, headers=auth_headers
    )
    assert fits.status_code == 200, fits.text
    assert fits.json()["value_cents"] == 2**62
