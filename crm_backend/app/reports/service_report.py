# app/reports/service_report.py
"""
Module: Analytics Reporting Service
Context: Pod C - Module 7 (Analytics).

Provides read-only access to aggregated data for dashboards.
Uses raw SQL queries for efficiency over large datasets.

Every query here is scoped to a tenant. The tenant id is a required argument so
a caller cannot accidentally read platform-wide numbers.
"""

import logging
from typing import Any, Dict, List, Optional
from sqlalchemy.orm import Session
from sqlalchemy import func, text

from app.services import deal_stages

logger = logging.getLogger(__name__)

#: Which statuses count as issued money, and which as still owed. Defined once in
#: app/core/invoice_status.py: the payment path writes "partial", and a list
#: written by hand here left part-paid invoices out of both figures.
from app.core.invoice_status import ISSUED_STATUSES, OWED_STATUSES as OPEN_STATUSES  # noqa: E402

class ReportService:
    def __init__(self, db: Session):
        self.db = db

    def get_kpi_counts(self, tenant_id: int) -> Dict[str, int]:
        """
        Calculates delivery KPIs (Sent vs Delivered vs Read vs Failed) for one
        tenant.

        bulk_messages has no tenant column of its own, so the scope comes
        through its parent job. Uses PostgreSQL's FILTER clause for a
        single-pass aggregation.
        """
        sql = text("""
            SELECT 
                COUNT(*) FILTER (WHERE m.status = 'sent') as sent,
                COUNT(*) FILTER (WHERE m.status = 'delivered') as delivered,
                COUNT(*) FILTER (WHERE m.status = 'read') as read,
                COUNT(*) FILTER (WHERE m.status = 'failed') as failed
            FROM bulk_messages m
            JOIN bulk_jobs j ON j.id = m.job_id
            WHERE j.tenant_id = :tenant_id
        """)
        
        result = self.db.execute(sql, {"tenant_id": tenant_id}).fetchone()
        
        if not result:
            return {"sent": 0, "delivered": 0, "read": 0, "failed": 0}
            
        # Convert SQLAlchemy Row to dictionary safely
        return dict(result._mapping)

    def get_sentiment_mix(self, tenant_id: int) -> List[Dict[str, Any]]:
        """
        Retrieves the sentiment distribution (e.g., 60% Positive, 10% Negative)
        for one tenant.
        
        Returns:
            List[Dict[str, Any]]: List of sentiment counts grouped by sentiment type.
        
        Raises:
            SQLAlchemyError: If the database query fails (bubbles up to caller).
        """
        sql = text("""
            SELECT sentiment, COUNT(*) as count 
            FROM chat_messages 
            WHERE sentiment IS NOT NULL 
              AND tenant_id = :tenant_id
            GROUP BY sentiment
        """)
        results = self.db.execute(sql, {"tenant_id": tenant_id}).fetchall()
        return [{"sentiment": row.sentiment, "count": row.count} for row in results]

    def get_avg_response_time(self, tenant_id: int) -> List[Dict[str, Any]]:
        """
        Retrieves average response time metrics for one tenant.
        Relies on a Materialized View ('v_avg_response') for performance; the
        view is keyed by conversation, so the tenant scope is joined in.
        
        Returns:
            List[Dict[str, Any]]: List of average response time records.
        
        Raises:
            SQLAlchemyError: If the database query fails (bubbles up to caller).
        """
        # We limit to 50 to prevent overloading the dashboard if the view is huge
        sql = text("""
            SELECT v.conversation_id, v.avg_response_seconds
            FROM v_avg_response v
            JOIN conversations c ON c.id = v.conversation_id
            WHERE c.tenant_id = :tenant_id
            LIMIT 50
        """)
        results = self.db.execute(sql, {"tenant_id": tenant_id}).fetchall()
        return [dict(row._mapping) for row in results]


# ---------------------------------------------------------------------------
# The sales summary
# ---------------------------------------------------------------------------
#
# What a person selling asks a CRM: what came in, what is still owed, what is in
# the pipeline, who buys from us, and how this month compares with the same
# month a year ago. Every number below is one tenant's, and money in a currency
# other than the workspace's is counted apart rather than added in.

# The chance of closing, per stage, used for the weighted forecast. A deal in
# negotiation is likelier than one that is merely qualified. These are the
# product's defaults, not a promise about any particular deal.
# The stage's suggestion lives in app/schemas/crm.py and nowhere else. This
# module used to carry its own copy - 25 and 75 where the product says 30 and 70 -
# so the report weighted a deal differently from the screen that created it. A
# second spelling of the same rule is the bug it was meant to prevent.

# The stage order is the workspace's own now, read from its stage rows.

# A quote that was sent to somebody and has since been decided one way or the
# other. A draft was never in front of a customer, so it is not a lost sale.
QUOTE_DECIDED = ("sent", "accepted", "declined", "expired")


def _month_key(value) -> str:
    return f"{value.year:04d}-{value.month:02d}"


#: What a workspace gets when its row somehow carries no zone. The column is not
#: nullable, so this is a belt for a row written before the column existed.
DEFAULT_ZONE = "Asia/Kolkata"


def workspace_zone(name: Optional[str]):
    """
    The workspace's clock, as a zone object.

    An IANA name rather than an offset: an offset cannot say when a month started
    for a place that moves its clocks twice a year. A name this build does not
    know falls back to the default rather than raising, because a report that
    refuses to run is worse than one grouped by the wrong clock, and the name is
    validated where it is set.
    """
    from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

    try:
        return ZoneInfo((name or DEFAULT_ZONE).strip() or DEFAULT_ZONE)
    except (ZoneInfoNotFoundError, ValueError):
        return ZoneInfo(DEFAULT_ZONE)


def _month_start(reference, months_back: int):
    """The first day of the month ``months_back`` before ``reference``'s month."""
    year, month = reference.year, reference.month - months_back
    while month <= 0:
        month += 12
        year -= 1
    return reference.replace(year=year, month=month, day=1, hour=0, minute=0, second=0, microsecond=0)


def _cents(amount) -> int:
    return int(round(float(amount or 0) * 100))


class SalesSummaryService:
    def __init__(self, db: Session):
        self.db = db

    def get_sales_summary(self, tenant_id: int):
        """The whole sales dashboard for one workspace: revenue by month, this month against the same month last year, pipeline, top customers, receivables and quote conversion."""
        from datetime import datetime, timezone

        from sqlalchemy import func

        from app.models.crm import Contact, Deal, DealStage
        from app.models.finance import Invoice, Payment
        from app.models.quote import Quote
        from app.models.tenant import Tenant
        from app.schemas.analytics import (
            MonthlyRevenue,
            QuoteConversion,
            ReceivablesAging,
            SalesSummary,
            StageValue,
            TopCustomer,
        )
        from app.services.module_service import is_enabled

        workspace = self.db.query(Tenant).filter(Tenant.id == tenant_id).first()
        currency = ((workspace.currency if workspace else None) or "USD").upper()

        # The workspace's own clock decides where a month starts. Grouping by the
        # database session's zone instead made the same invoice count in December
        # on one deployment and January on another, which is a report a shop
        # cannot reconcile against its own books.
        zone_name = (workspace.timezone if workspace else None) or DEFAULT_ZONE
        zone = workspace_zone(zone_name)

        now = datetime.now(timezone.utc)
        local_now = now.astimezone(zone)
        window_start = _month_start(local_now, 11)
        month_of = lambda column: func.date_trunc("month", func.timezone(zone_name, column))

        # A workspace that never set a currency on an invoice meant its own.
        invoice_currency = func.coalesce(func.upper(Invoice.currency), currency)
        in_workspace_currency = invoice_currency == currency

        months = [_month_start(local_now, back) for back in range(11, -1, -1)]
        invoiced = {_month_key(m): 0 for m in months}
        collected = {_month_key(m): 0 for m in months}

        invoiced_rows = (
            self.db.query(
                month_of(func.coalesce(Invoice.issued_at, Invoice.created_at)),
                func.sum(Invoice.total_amount),
            )
            .filter(
                Invoice.tenant_id == tenant_id,
                Invoice.status.in_(ISSUED_STATUSES),
                in_workspace_currency,
                func.coalesce(Invoice.issued_at, Invoice.created_at) >= window_start,
            )
            .group_by(month_of(func.coalesce(Invoice.issued_at, Invoice.created_at)))
            .all()
        )
        for month, total in invoiced_rows:
            invoiced[_month_key(month)] = _cents(total)

        collected_rows = (
            self.db.query(month_of(Payment.payment_date), func.sum(Payment.amount))
            .join(Invoice, Payment.invoice_id == Invoice.id)
            .filter(
                Payment.tenant_id == tenant_id,
                Invoice.tenant_id == tenant_id,
                in_workspace_currency,
                Payment.payment_date >= window_start,
            )
            .group_by(month_of(Payment.payment_date))
            .all()
        )
        for month, total in collected_rows:
            collected[_month_key(month)] = _cents(total)

        series = [
            MonthlyRevenue(
                month=_month_key(m),
                invoiced_cents=invoiced[_month_key(m)],
                collected_cents=collected[_month_key(m)],
            )
            for m in months
        ]
        this_month = series[-1]
        # The window is the last twelve months, so the same month a year ago is
        # the one month it does not cover. Read it separately rather than let a
        # missing comparison read as "no sales last year".
        last_year_start = _month_start(now, 12)
        last_year_end = _month_start(now, 11)
        last_year_invoiced = (
            self.db.query(func.sum(Invoice.total_amount))
            .filter(
                Invoice.tenant_id == tenant_id,
                Invoice.status.in_(ISSUED_STATUSES),
                in_workspace_currency,
                func.coalesce(Invoice.issued_at, Invoice.created_at) >= last_year_start,
                func.coalesce(Invoice.issued_at, Invoice.created_at) < last_year_end,
            )
            .scalar()
        )
        last_year_collected = (
            self.db.query(func.sum(Payment.amount))
            .join(Invoice, Payment.invoice_id == Invoice.id)
            .filter(
                Payment.tenant_id == tenant_id,
                Invoice.tenant_id == tenant_id,
                in_workspace_currency,
                Payment.payment_date >= last_year_start,
                Payment.payment_date < last_year_end,
            )
            .scalar()
        )
        same_month_last_year = MonthlyRevenue(
            month=_month_key(last_year_start),
            invoiced_cents=_cents(last_year_invoiced),
            collected_cents=_cents(last_year_collected),
        )

        # Money in other currencies, so it is visible without being added in.
        other_rows = (
            self.db.query(invoice_currency, func.sum(Payment.amount))
            .join(Invoice, Payment.invoice_id == Invoice.id)
            .filter(
                Payment.tenant_id == tenant_id,
                Invoice.tenant_id == tenant_id,
                invoice_currency != currency,
                Payment.payment_date >= window_start,
            )
            .group_by(invoice_currency)
            .all()
        )
        from app.schemas.analytics import RevenueInOtherCurrency

        other_currencies = [
            RevenueInOtherCurrency(currency=code or currency, amount_cents=_cents(total))
            for code, total in other_rows
            if _cents(total)
        ]

        # What is still owed, by how long it is past due. Read as rows because
        # each invoice's outstanding is its total less what was paid against it,
        # and that subtraction is clearer here than in a CASE over a subquery.
        paid_by_invoice = dict(
            self.db.query(Payment.invoice_id, func.sum(Payment.amount))
            .filter(Payment.tenant_id == tenant_id)
            .group_by(Payment.invoice_id)
            .all()
        )
        receivables = ReceivablesAging()
        open_invoices = (
            self.db.query(Invoice)
            .filter(
                Invoice.tenant_id == tenant_id,
                Invoice.status.in_(OPEN_STATUSES),
                in_workspace_currency,
            )
            .all()
        )
        from app.services.money import credits_by_invoice

        credited = credits_by_invoice(self.db, tenant_id)
        for invoice in open_invoices:
            outstanding = (
                _cents(invoice.total_amount)
                - _cents(paid_by_invoice.get(invoice.id, 0))
                - _cents(credited.get(invoice.id, 0))
            )
            if outstanding <= 0:
                continue
            receivables.invoice_count += 1
            receivables.total_cents += outstanding
            if invoice.due_date is None:
                receivables.current_cents += outstanding
                continue
            overdue_days = (now - invoice.due_date).days
            if overdue_days <= 0:
                receivables.current_cents += outstanding
            elif overdue_days <= 30:
                receivables.days_1_30_cents += outstanding
            elif overdue_days <= 60:
                receivables.days_31_60_cents += outstanding
            elif overdue_days <= 90:
                receivables.days_61_90_cents += outstanding
            else:
                receivables.over_90_cents += outstanding

        top_rows = (
            self.db.query(Contact.id, Contact.name, func.sum(Payment.amount))
            .join(Invoice, Invoice.contact_id == Contact.id)
            .join(Payment, Payment.invoice_id == Invoice.id)
            .filter(
                Contact.tenant_id == tenant_id,
                Invoice.tenant_id == tenant_id,
                Payment.tenant_id == tenant_id,
                in_workspace_currency,
                Payment.payment_date >= window_start,
            )
            .group_by(Contact.id, Contact.name)
            .order_by(func.sum(Payment.amount).desc())
            .limit(5)
            .all()
        )
        top_customers = [
            TopCustomer(contact_id=contact_id, name=name, collected_cents=_cents(total))
            for contact_id, name, total in top_rows
        ]

        # Quotes: how many we sent, how many came back a yes.
        quote_rows = (
            self.db.query(Quote.status, func.count(Quote.id), func.coalesce(func.sum(Quote.total_amount), 0))
            .filter(Quote.tenant_id == tenant_id)
            .group_by(Quote.status)
            .all()
        )
        by_status = {status: (count, total) for status, count, total in quote_rows}
        quotes = QuoteConversion()
        for status in QUOTE_DECIDED:
            count, total = by_status.get(status, (0, 0))
            quotes.sent += count
            quotes.quoted_cents += _cents(total)
        quotes.accepted = by_status.get("accepted", (0, 0))[0]
        quotes.declined = by_status.get("declined", (0, 0))[0]
        quotes.accepted_cents = _cents(by_status.get("accepted", (0, 0))[1])
        if quotes.sent:
            quotes.conversion_percent = int(round(100 * quotes.accepted / quotes.sent))

        pipeline = None
        pipeline_weighted = None
        if is_enabled(self.db, tenant_id, "deals"):
            # The weighted number is the STORED probability multiplied out, not
            # the stage's suggestion applied again: the stage suggests a number
            # when a deal is created and the row keeps whatever the rep said
            # after that. Recomputing here would give one deal two answers - the
            # deals-board defect, in the report this time.
            stage_rows = (
                self.db.query(
                    DealStage.name,
                    func.count(Deal.id),
                    func.coalesce(func.sum(Deal.value_cents), 0),
                    func.coalesce(
                        func.sum(Deal.value_cents * func.coalesce(Deal.probability, 0)), 0
                    ),
                )
                .join(DealStage, DealStage.id == Deal.stage_id)
                .filter(Deal.tenant_id == tenant_id, DealStage.tenant_id == tenant_id)
                .group_by(DealStage.name)
                .all()
            )
            by_stage = {stage: (count, value, weighted) for stage, count, value, weighted in stage_rows}
            pipeline = []
            pipeline_weighted = 0
            for stage in [row.name for row in deal_stages.stages_for(self.db, tenant_id)]:
                count, value, weighted_parts = by_stage.get(stage, (0, 0, 0))
                weighted = int(weighted_parts) // 100
                pipeline.append(
                    StageValue(
                        stage=stage,
                        deal_count=count,
                        value_cents=int(value),
                        weighted_cents=weighted,
                    )
                )
                pipeline_weighted += weighted

        return SalesSummary(
            currency=currency,
            months=series,
            this_month=this_month,
            same_month_last_year=same_month_last_year,
            pipeline=pipeline,
            pipeline_weighted_cents=pipeline_weighted,
            top_customers=top_customers,
            receivables=receivables,
            quotes=quotes,
            revenue_in_other_currencies=other_currencies,
        )
