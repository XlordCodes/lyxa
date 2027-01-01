# tests/integration/test_sales_summary.py
"""
The sales summary: what came in, what is owed, what is in the pipeline.

Every figure here is checked against rows the test wrote itself, so a query that
counted the wrong thing (a draft quote as a lost sale, a partly paid invoice at
its full value, another workspace's money) fails rather than quietly reporting a
plausible number.
"""

from datetime import datetime, timedelta, timezone

import pytest
from httpx import AsyncClient

from app.models.crm import Contact, Deal, Lead
from app.models.finance import Invoice, Payment
from app.models.quote import Quote
from app.services.module_service import set_module
from tests.stages import stage_id_for

pytestmark = pytest.mark.asyncio

NOW = datetime.now(timezone.utc)


def _contact(db, tenant_id: int, name: str, owner_id: int) -> Contact:
    contact = Contact(tenant_id=tenant_id, name=name, phone=f"+9198{abs(hash(name)) % 100000000:08d}", owner_id=owner_id)
    db.add(contact)
    db.commit()
    db.refresh(contact)
    return contact


def _invoice(db, tenant_id: int, contact_id: int, amount: str, *, issued_at=None, due_at=None,
             status="issued", currency="USD") -> Invoice:
    invoice = Invoice(
        tenant_id=tenant_id,
        contact_id=contact_id,
        total_amount=amount,
        currency=currency,
        status=status,
        issued_at=issued_at,
        due_date=due_at,
    )
    db.add(invoice)
    db.commit()
    db.refresh(invoice)
    return invoice


def _payment(db, tenant_id: int, invoice_id: int, amount: str, when=None) -> Payment:
    payment = Payment(
        tenant_id=tenant_id,
        invoice_id=invoice_id,
        amount=amount,
        payment_date=when or NOW,
    )
    db.add(payment)
    db.commit()
    return payment


def _workspace_in(db, me, code: str = "USD"):
    """
    Say which money the workspace keeps.

    The summary reports in the workspace currency, and these tests are about
    dollar arithmetic. Relying on the product's default made them break the day
    the default changed, which is a test that measures the default rather than
    the arithmetic.
    """
    from app.models.tenant import Tenant

    tenant = db.get(Tenant, me.tenant_id)
    tenant.currency = code
    db.commit()

async def _summary(client, headers):
    res = await client.get("/v1/api/analytics/sales-summary", headers=headers)
    assert res.status_code == 200, res.text
    return res.json()


def _middle_of_previous_month(reference):
    """The 15th at midday, in the month before ``reference``, in UTC."""
    first_of_this = reference.replace(day=1, hour=12, minute=0, second=0, microsecond=0)
    return (first_of_this - timedelta(days=20)).replace(day=15)


async def test_money_is_counted_in_the_month_it_happened(
    client: AsyncClient, db_session, make_workspace_user, headers_for
):
    me = make_workspace_user()
    _workspace_in(db_session, me)
    buyer = _contact(db_session, me.tenant_id, "Buyer One", me.id)

    this_month = _invoice(db_session, me.tenant_id, buyer.id, "1000.00", issued_at=NOW, status="paid")
    # The middle of the previous month, not 32 days back. Thirty-two days before
    # the first hours of a month lands on the last hours of the month before it,
    # and the report groups by month in the database's own timezone: on a
    # database set to IST that timestamp is the first of the month, so the money
    # is counted in the month after the one this test named and the assertion
    # failed for about five hours a day. The 15th has no such edge.
    last_month = _middle_of_previous_month(NOW)
    _invoice(db_session, me.tenant_id, buyer.id, "500.00", issued_at=last_month, status="paid")
    _payment(db_session, me.tenant_id, this_month.id, "1000.00", NOW)

    body = await _summary(client, headers_for(me))

    assert body["this_month"]["invoiced_cents"] == 100000
    assert body["this_month"]["collected_cents"] == 100000
    by_month = {month["month"]: month for month in body["months"]}
    assert by_month[last_month.strftime("%Y-%m")]["invoiced_cents"] == 50000
    assert by_month[last_month.strftime("%Y-%m")]["collected_cents"] == 0


async def test_the_same_month_last_year_is_read_even_though_it_is_outside_the_window(
    client: AsyncClient, db_session, make_workspace_user, headers_for
):
    me = make_workspace_user()
    _workspace_in(db_session, me)
    buyer = _contact(db_session, me.tenant_id, "Last Year", me.id)

    last_year = (NOW.replace(day=15) - timedelta(days=365)).replace(
        day=15, hour=12, minute=0, second=0, microsecond=0
    )
    invoice = _invoice(db_session, me.tenant_id, buyer.id, "700.00", issued_at=last_year, status="paid")
    _payment(db_session, me.tenant_id, invoice.id, "700.00", last_year)

    body = await _summary(client, headers_for(me))

    assert body["same_month_last_year"]["month"] == last_year.strftime("%Y-%m")
    assert body["same_month_last_year"]["invoiced_cents"] == 70000
    assert body["same_month_last_year"]["collected_cents"] == 70000
    # The twelve-month series starts after it, so it is not double counted there.
    assert last_year.strftime("%Y-%m") not in {month["month"] for month in body["months"]}


async def test_receivables_age_by_how_late_they_are(
    client: AsyncClient, db_session, make_workspace_user, headers_for
):
    me = make_workspace_user()
    _workspace_in(db_session, me)
    buyer = _contact(db_session, me.tenant_id, "Slow Payer", me.id)

    _invoice(db_session, me.tenant_id, buyer.id, "100.00", due_at=NOW - timedelta(days=10))
    _invoice(db_session, me.tenant_id, buyer.id, "200.00", due_at=NOW - timedelta(days=45))
    _invoice(db_session, me.tenant_id, buyer.id, "400.00", due_at=NOW - timedelta(days=100))
    _invoice(db_session, me.tenant_id, buyer.id, "800.00", due_at=NOW + timedelta(days=10))
    # Paid and cancelled invoices are not owed at all.
    _invoice(db_session, me.tenant_id, buyer.id, "999.00", due_at=NOW - timedelta(days=10), status="paid")
    _invoice(db_session, me.tenant_id, buyer.id, "999.00", due_at=NOW - timedelta(days=10), status="cancelled")

    body = await _summary(client, headers_for(me))
    aging = body["receivables"]

    assert aging["days_1_30_cents"] == 10000
    assert aging["days_31_60_cents"] == 20000
    assert aging["over_90_cents"] == 40000
    assert aging["current_cents"] == 80000
    assert aging["total_cents"] == 150000
    assert aging["invoice_count"] == 4


async def test_a_partly_paid_invoice_is_owed_only_for_the_rest(
    client: AsyncClient, db_session, make_workspace_user, headers_for
):
    me = make_workspace_user()
    _workspace_in(db_session, me)
    buyer = _contact(db_session, me.tenant_id, "Half Paid", me.id)
    invoice = _invoice(db_session, me.tenant_id, buyer.id, "1000.00", due_at=NOW - timedelta(days=5))
    _payment(db_session, me.tenant_id, invoice.id, "600.00")

    body = await _summary(client, headers_for(me))

    assert body["receivables"]["days_1_30_cents"] == 40000
    assert body["receivables"]["total_cents"] == 40000


async def test_top_customers_rank_by_money_actually_collected(
    client: AsyncClient, db_session, make_workspace_user, headers_for
):
    me = make_workspace_user()
    _workspace_in(db_session, me)
    big = _contact(db_session, me.tenant_id, "Big Spender", me.id)
    small = _contact(db_session, me.tenant_id, "Small Spender", me.id)
    # A large invoice nobody paid is not a customer worth ranking.
    _invoice(db_session, me.tenant_id, small.id, "9000.00", issued_at=NOW)

    big_invoice = _invoice(db_session, me.tenant_id, big.id, "500.00", issued_at=NOW, status="paid")
    _payment(db_session, me.tenant_id, big_invoice.id, "500.00")
    small_invoice = _invoice(db_session, me.tenant_id, small.id, "100.00", issued_at=NOW, status="paid")
    _payment(db_session, me.tenant_id, small_invoice.id, "100.00")

    body = await _summary(client, headers_for(me))

    assert [row["name"] for row in body["top_customers"]] == ["Big Spender", "Small Spender"]
    assert body["top_customers"][0]["collected_cents"] == 50000


async def test_a_draft_quote_is_not_a_lost_sale(
    client: AsyncClient, db_session, make_workspace_user, headers_for
):
    me = make_workspace_user()
    _workspace_in(db_session, me)
    for status, total in (("draft", "100.00"), ("sent", "200.00"), ("accepted", "300.00"),
                          ("declined", "400.00")):
        db_session.add(
            Quote(tenant_id=me.tenant_id, number=f"Q-{status}", status=status, total_amount=total)
        )
    db_session.commit()

    body = await _summary(client, headers_for(me))
    quotes = body["quotes"]

    assert quotes["sent"] == 3, "the draft was never in front of a customer"
    assert quotes["accepted"] == 1
    assert quotes["declined"] == 1
    assert quotes["quoted_cents"] == 90000
    assert quotes["accepted_cents"] == 30000
    assert quotes["conversion_percent"] == 33


async def test_the_pipeline_is_weighted_by_the_stored_probability(
    client: AsyncClient, db_session, make_workspace_user, headers_for
):
    """
    The number on the row, not the stage's suggestion applied again.

    This test used to seed deals with no probability and expect the stage's
    percentage (75 for negotiation) to be multiplied out here. That is the defect
    #406 removed: the report carried its own copy of the stage table and gave a
    deal a different number from the screen that created it. A deal created
    through the API stores the stage's suggestion, so the suggestion still shows
    up - it is just read from the row.
    """
    me = make_workspace_user()
    _workspace_in(db_session, me)
    lead = Lead(tenant_id=me.tenant_id, name="Pipeline Lead", owner_id=me.id)
    db_session.add(lead)
    db_session.commit()
    db_session.refresh(lead)
    db_session.add_all([
        # 70 is what the product stores for negotiation when nobody says otherwise.
        Deal(tenant_id=me.tenant_id, lead_id=lead.id, value_cents=100000, stage_id=stage_id_for(db_session, me.tenant_id, "negotiation"), probability=70),
        Deal(tenant_id=me.tenant_id, lead_id=lead.id, value_cents=200000, stage_id=stage_id_for(db_session, me.tenant_id, "won"), probability=100),
        Deal(tenant_id=me.tenant_id, lead_id=lead.id, value_cents=400000, stage_id=stage_id_for(db_session, me.tenant_id, "lost"), probability=0),
        # Nothing stored: it contributes nothing rather than being guessed into
        # the forecast.
        Deal(tenant_id=me.tenant_id, lead_id=lead.id, value_cents=500000, stage_id=stage_id_for(db_session, me.tenant_id, "qualified"), probability=None),
    ])
    db_session.commit()

    body = await _summary(client, headers_for(me))
    stages = {row["stage"]: row for row in body["pipeline"]}

    assert stages["negotiation"]["weighted_cents"] == 70000
    assert stages["won"]["weighted_cents"] == 200000
    assert stages["lost"]["weighted_cents"] == 0
    assert stages["qualified"]["value_cents"] == 500000
    assert stages["qualified"]["weighted_cents"] == 0, (
        "a deal with no stored probability is not guessed into the forecast"
    )
    assert stages["new"]["deal_count"] == 0
    assert body["pipeline_weighted_cents"] == 270000


async def test_a_workspace_without_the_deals_module_has_no_pipeline(
    client: AsyncClient, db_session, make_workspace_user, headers_for
):
    me = make_workspace_user()
    _workspace_in(db_session, me)
    set_module(db_session, me.tenant_id, "deals", False)

    body = await _summary(client, headers_for(me))

    assert body["pipeline"] is None, "a shop has no pipeline to be empty"
    assert body["pipeline_weighted_cents"] is None


async def test_another_workspaces_money_never_appears(
    client: AsyncClient, db_session, make_workspace_user, headers_for
):
    me = make_workspace_user()
    _workspace_in(db_session, me)
    other = make_workspace_user()
    _workspace_in(db_session, other)
    mine = _contact(db_session, me.tenant_id, "Mine", me.id)
    theirs = _contact(db_session, other.tenant_id, "Theirs", other.id)

    my_invoice = _invoice(db_session, me.tenant_id, mine.id, "100.00", issued_at=NOW, status="paid")
    _payment(db_session, me.tenant_id, my_invoice.id, "100.00")
    their_invoice = _invoice(db_session, other.tenant_id, theirs.id, "999.00", issued_at=NOW, status="paid")
    _payment(db_session, other.tenant_id, their_invoice.id, "999.00")
    _invoice(db_session, other.tenant_id, theirs.id, "5000.00", due_at=NOW - timedelta(days=20))

    body = await _summary(client, headers_for(me))

    assert body["this_month"]["invoiced_cents"] == 10000
    assert body["this_month"]["collected_cents"] == 10000
    assert body["receivables"]["total_cents"] == 0
    assert [row["name"] for row in body["top_customers"]] == ["Mine"]


async def test_money_in_another_currency_is_reported_beside_the_total(
    client: AsyncClient, db_session, make_workspace_user, headers_for
):
    me = make_workspace_user()
    _workspace_in(db_session, me)
    buyer = _contact(db_session, me.tenant_id, "Exporter", me.id)
    dollars = _invoice(db_session, me.tenant_id, buyer.id, "250.00", issued_at=NOW,
                       status="paid", currency="USD")
    _payment(db_session, me.tenant_id, dollars.id, "250.00")
    rupees = _invoice(db_session, me.tenant_id, buyer.id, "1000.00", issued_at=NOW,
                      status="paid", currency="INR")
    _payment(db_session, me.tenant_id, rupees.id, "1000.00")

    body = await _summary(client, headers_for(me))

    assert body["currency"] == "USD"
    assert body["this_month"]["collected_cents"] == 25000, "a rupee is not a dollar"
    assert body["revenue_in_other_currencies"] == [{"currency": "INR", "amount_cents": 100000}]


async def test_an_empty_workspace_reports_zeros_rather_than_failing(
    client: AsyncClient, db_session, make_workspace_user, headers_for
):
    me = make_workspace_user()
    _workspace_in(db_session, me)

    body = await _summary(client, headers_for(me))

    assert body["this_month"]["invoiced_cents"] == 0
    assert len(body["months"]) == 12
    assert body["receivables"]["total_cents"] == 0
    assert body["quotes"]["conversion_percent"] == 0
    assert body["top_customers"] == []
