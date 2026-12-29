# app/reports/datasets.py
"""
What a report may be built from, and nothing else.

This registry is the whole safety story of the report builder. A builder that
lets a caller name any table or column is an injection surface and a cross-tenant
leak waiting to happen, so a report can only name what is written here: a
dataset, its columns, and the filters each column allows. Anything else is
refused by name rather than silently ignored.

The columns are the ones a person would actually report on - the id and the
tenant are not among them, because a report is about the work, not about the
rows' plumbing.
"""

from typing import Dict, List, Optional

#: The filter operations a column may offer. Kept small on purpose: each one is a
#: shape the builder has to get right, and a shape nobody asked for is a shape
#: nobody tested.
OPS = ("eq", "in", "between", "contains")


class Column:
    """One reportable column: how it is named, what it holds, how it can be filtered."""

    def __init__(self, key: str, label: str, kind: str, ops: List[str], attribute: Optional[str] = None):
        self.key = key
        self.label = label
        #: text, number, date or currency. Currency and number are the ones that
        #: can be summed in a grouped report.
        self.kind = kind
        self.ops = ops
        #: The model attribute, when the report's name for it differs.
        self.attribute = attribute or key


class Dataset:
    """A table a report may be built over, with the columns it exposes."""

    def __init__(self, key: str, label: str, model, columns: List[Column]):
        self.key = key
        self.label = label
        self.model = model
        self.columns = columns
        self._by_key: Dict[str, Column] = {column.key: column for column in columns}

    def column(self, key: str) -> Optional[Column]:
        """One column by the name a report uses, or None when it does not offer it."""
        return self._by_key.get(key)


def _deals():
    from app.models.crm import Deal

    return Dataset(
        "deals",
        "Deals",
        Deal,
        [
            Column("stage", "Stage", "text", ["eq", "in"], attribute="stage_id"),
            Column("value_cents", "Value", "currency", ["between"]),
            Column("currency", "Currency", "text", ["eq", "in"]),
            Column("seller_id", "Seller", "number", ["eq", "in"]),
            Column("contact_id", "Customer", "number", ["eq", "in"]),
            Column("expected_close_date", "Expected to close", "date", ["between"]),
            Column("closed_at", "Closed on", "date", ["between"]),
            Column("probability", "Chance", "number", ["between"]),
            Column("lost_reason", "Lost because", "text", ["contains"]),
            Column("created_at", "Created on", "date", ["between"]),
        ],
    )


def _invoices():
    from app.models.finance import Invoice

    return Dataset(
        "invoices",
        "Invoices",
        Invoice,
        [
            Column("invoice_number", "Number", "text", ["eq", "contains"]),
            Column("status", "Status", "text", ["eq", "in"]),
            Column("total_amount", "Total", "currency", ["between"]),
            Column("currency", "Currency", "text", ["eq", "in"]),
            Column("contact_id", "Customer", "number", ["eq", "in"]),
            Column("due_date", "Due", "date", ["between"]),
            Column("issued_at", "Issued", "date", ["between"]),
            Column("created_at", "Created on", "date", ["between"]),
            Column("cancelled_at", "Voided on", "date", ["between"]),
        ],
    )


def _payments():
    from app.models.finance import Payment

    return Dataset(
        "payments",
        "Payments",
        Payment,
        [
            Column("amount", "Amount", "currency", ["between"]),
            Column("method", "Method", "text", ["eq", "in"]),
            Column("invoice_id", "Invoice", "number", ["eq", "in"]),
            Column("payment_date", "Paid on", "date", ["between"]),
        ],
    )


def _contacts():
    from app.models.crm import Contact

    return Dataset(
        "contacts",
        "Customers",
        Contact,
        [
            Column("name", "Name", "text", ["contains", "eq"]),
            Column("email", "Email", "text", ["contains", "eq"]),
            Column("phone", "Phone", "text", ["contains", "eq"]),
            Column("owner_id", "Owner", "number", ["eq", "in"]),
            Column("created_at", "Added on", "date", ["between"]),
        ],
    )


def _leads():
    from app.models.crm import Lead

    return Dataset(
        "leads",
        "Leads",
        Lead,
        [
            Column("name", "Name", "text", ["contains", "eq"]),
            Column("status", "Status", "text", ["eq", "in"]),
            Column("owner_id", "Owner", "number", ["eq", "in"]),
            Column("created_at", "Added on", "date", ["between"]),
        ],
    )


def _credit_notes():
    from app.models.finance import CreditNote

    return Dataset(
        "credit_notes",
        "Credit notes",
        CreditNote,
        [
            Column("number", "Number", "text", ["eq", "contains"]),
            Column("amount", "Amount", "currency", ["between"]),
            Column("currency", "Currency", "text", ["eq", "in"]),
            Column("invoice_id", "Invoice", "number", ["eq", "in"]),
            Column("reason", "Reason", "text", ["contains"]),
            Column("created_at", "Written on", "date", ["between"]),
        ],
    )


_BUILDERS = {
    "deals": _deals,
    "invoices": _invoices,
    "payments": _payments,
    "contacts": _contacts,
    "leads": _leads,
    "credit_notes": _credit_notes,
}


def dataset(key: str) -> Optional[Dataset]:
    """One dataset by name, or None when a report names something that is not here."""
    builder = _BUILDERS.get(key)
    return builder() if builder else None


def all_datasets() -> List[Dataset]:
    """Every dataset a report may be built over, in the order a screen should list them."""
    return [builder() for builder in _BUILDERS.values()]
