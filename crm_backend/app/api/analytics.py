# app/api/analytics.py
"""
Module: Analytics & BI API
Context: Pod C - Module 7 (Reporting).

Exposes read-only endpoints for high-level business metrics.
"""

from datetime import datetime, timedelta, timezone
from fastapi import APIRouter, Depends
from sqlalchemy.orm import Session
from sqlalchemy import func
from app.database import get_db
from app.reports.service_report import ReportService, SalesSummaryService
from app.models import User, Contact, Deal, Invoice, Payment
from app.models.tenant import Tenant
from app.core.permissions import require_viewer
from app.services import dashboard_cache
from app.schemas.analytics import DashboardKPIs, RevenueInOtherCurrency, SalesSummary

router = APIRouter()


@router.get("/dashboard/kpis", response_model=DashboardKPIs)
def get_dashboard_kpis(
    db: Session = Depends(get_db),
    current_user: User = Depends(require_viewer())
):
    """
    Get tenant-scoped dashboard KPIs for the authenticated user's workspace.
    All metrics are strictly isolated by tenant_id to prevent cross-workspace data leaks.
    """
    tenant_id = current_user.tenant_id

    # Six counting queries per open. Kept for a minute per workspace so a burst
    # of reloads costs one set, and computed again the moment it is stale.
    return dashboard_cache.cached(
        tenant_id, lambda: _compute_dashboard_kpis(db, tenant_id)
    )


def _compute_dashboard_kpis(db: Session, tenant_id: int) -> DashboardKPIs:
    total_contacts = db.query(func.count(Contact.id))\
        .filter(Contact.tenant_id == tenant_id)\
        .scalar() or 0
    
    total_users = db.query(func.count(User.id))\
        .filter(User.tenant_id == tenant_id)\
        .scalar() or 0
    
    # The pipeline numbers belong to the deals module. Without it they are not
    # reported at all, rather than reported as zero.
    from app.services.module_service import is_enabled

    has_deals = is_enabled(db, tenant_id, "deals")
    if has_deals:
        total_deals = db.query(func.count(Deal.id))\
            .filter(Deal.tenant_id == tenant_id)\
            .scalar() or 0
        # Deal status column not implemented yet - return safe defaults
        active_deals = total_deals
    else:
        total_deals = None
        active_deals = None

    # "Revenue, 30 days" is money received in the window, not the value of the
    # deals that were opened in it. A deal in the pipeline has paid nothing;
    # counting its value here made the card a pipeline number wearing a
    # revenue label. Pipeline value has its own place on the Finance screen.
    #
    # Payments are grouped by the currency of the invoice they paid. Only the
    # ones in the workspace currency can be added together: a rupee and a
    # dollar do not sum without an exchange rate, and this workspace has not
    # set one. The others are reported alongside rather than dropped, so the
    # card can say they exist.
    revenue_since = datetime.now(timezone.utc) - timedelta(days=30)
    workspace = db.query(Tenant).filter(Tenant.id == tenant_id).first()
    workspace_currency = (workspace.currency if workspace else None) or "USD"

    paid_by_currency = (
        db.query(Invoice.currency, func.sum(Payment.amount))
        .join(Invoice, Payment.invoice_id == Invoice.id)
        .filter(
            Payment.tenant_id == tenant_id,
            Invoice.tenant_id == tenant_id,
            Payment.payment_date >= revenue_since,
        )
        .group_by(Invoice.currency)
        .all()
    )

    revenue_cents = 0
    other_currencies = []
    for code, amount in paid_by_currency:
        # amounts are stored in currency units to two decimal places
        cents = int(round(float(amount or 0) * 100))
        if cents == 0:
            continue
        if (code or workspace_currency).upper() == workspace_currency.upper():
            revenue_cents += cents
        else:
            other_currencies.append(
                RevenueInOtherCurrency(currency=(code or workspace_currency).upper(), amount_cents=cents)
            )

    return DashboardKPIs(
        total_contacts=total_contacts,
        total_users=total_users,
        total_deals=total_deals,
        active_deals=active_deals,
        revenue_last_30_days_cents=revenue_cents,
        revenue_in_other_currencies=other_currencies,
        currency=workspace_currency.upper(),
    )


@router.get("/kpis")
def get_kpis(
    db: Session = Depends(get_db),
    current_user: User = Depends(require_viewer())
):
    """
    Get delivery KPIs (Sent/Delivered/Read/Failed counts) for this workspace.
    """
    return ReportService(db).get_kpi_counts(current_user.tenant_id)

@router.get("/sentiment")
def get_sentiment(
    db: Session = Depends(get_db),
    current_user: User = Depends(require_viewer())
):
    """
    Get the sentiment distribution across this workspace's messages.
    Useful for pie charts.
    """
    return ReportService(db).get_sentiment_mix(current_user.tenant_id)

@router.get("/avg-response")
def get_response_time(
    db: Session = Depends(get_db),
    current_user: User = Depends(require_viewer())
):
    """
    Get average response time metrics per conversation for this workspace.
    """
    return ReportService(db).get_avg_response_time(current_user.tenant_id)

@router.get("/sales-summary", response_model=SalesSummary)
def get_sales_summary(
    db: Session = Depends(get_db),
    current_user: User = Depends(require_viewer()),
):
    """
    The sales picture for this workspace: money invoiced and collected by month,
    the same month a year ago, the pipeline by stage with a weighted forecast,
    the customers who paid the most, what is owed by how late it is, and what
    became of the quotes we sent.

    Every number is this workspace's. Money in another currency is reported
    beside the totals, never added into them.
    """
    return SalesSummaryService(db).get_sales_summary(current_user.tenant_id)
