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

    # Deal counts are None in a workspace that does not have the deals module.
    # Not zero: zero is a claim that the pipeline is empty, and a retailer has
    # no pipeline to be empty. A screen shows the card when the number is
    # there and leaves it out when it is not.
    total_deals: int | None = None
    active_deals: int | None = None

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


# ---------------------------------------------------------------------------
# The sales summary
# ---------------------------------------------------------------------------
#
# One screen that answers the questions a person selling actually asks: what
# came in, what is still owed, what is in the pipeline, who buys from us, and
# how this month compares with the same month a year ago. Money is cents in the
# workspace currency; anything in another currency is reported apart, because a
# rupee and a dollar do not add up without an exchange rate this workspace has
# not set.


class MonthlyRevenue(BaseModel):
    """Money invoiced and money collected in one calendar month."""
    month: str  # YYYY-MM, in UTC
    invoiced_cents: int = 0
    collected_cents: int = 0


class StageValue(BaseModel):
    """One pipeline stage: how many deals, what they are worth, what to expect."""
    stage: str
    deal_count: int = 0
    value_cents: int = 0
    # Value times the STORED probability on each deal, added up. Not the stage's
    # suggestion applied again: the stage suggests a number when a deal is created
    # and the row keeps what the rep said after that. A deal with nothing stored
    # contributes nothing rather than being guessed into the forecast.
    weighted_cents: int = 0


class TopCustomer(BaseModel):
    """A customer, by money actually collected from them."""
    contact_id: int
    name: str
    collected_cents: int = 0


class ReceivablesAging(BaseModel):
    """What is owed to us, by how long it is past due."""
    current_cents: int = 0
    days_1_30_cents: int = 0
    days_31_60_cents: int = 0
    days_61_90_cents: int = 0
    over_90_cents: int = 0
    total_cents: int = 0
    invoice_count: int = 0


class QuoteConversion(BaseModel):
    """What happened to the quotes we sent."""
    sent: int = 0
    accepted: int = 0
    declined: int = 0
    conversion_percent: int = 0
    quoted_cents: int = 0
    accepted_cents: int = 0


class SalesSummary(BaseModel):
    """
    The sales picture for one workspace.

    ``pipeline`` is None, not empty, when the workspace does not have the deals
    module: an empty list would say the pipeline is empty, and a shop has no
    pipeline to be empty.
    """
    currency: str = "USD"
    months: list[MonthlyRevenue] = []
    this_month: MonthlyRevenue
    same_month_last_year: MonthlyRevenue
    pipeline: list[StageValue] | None = None
    pipeline_weighted_cents: int | None = None
    top_customers: list[TopCustomer] = []
    receivables: ReceivablesAging
    quotes: QuoteConversion
    revenue_in_other_currencies: list[RevenueInOtherCurrency] = []
