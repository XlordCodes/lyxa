# app/schemas/analytics.py
"""
Analytics and Dashboard Pydantic Schemas
"""

from pydantic import BaseModel, ConfigDict


class RevenueInOtherCurrency(BaseModel):
    """Money received in a currency other than the workspace's own."""
    currency: str
    amount_cents: int


class DashboardKPIs(BaseModel):
    """
    Dashboard key performance indicators for a specific tenant workspace.
    All values are scoped strictly to the authenticated user's tenant.
    """
    total_contacts: int
    total_users: int
    total_deals: int
    active_deals: int

    # Money actually received in the last 30 days, in the workspace currency.
    revenue_last_30_days_cents: int = 0
    # Payments received in the window on invoices denominated in some other
    # currency. They cannot be added to the total above without an exchange
    # rate, so they are reported separately instead of being dropped or
    # silently added as if a dollar were a rupee.
    revenue_in_other_currencies: list[RevenueInOtherCurrency] = []
    # The workspace currency the total is expressed in.
    currency: str = "USD"

    model_config = ConfigDict(from_attributes=True)
