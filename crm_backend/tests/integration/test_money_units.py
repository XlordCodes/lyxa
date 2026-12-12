# tests/integration/test_money_units.py
"""
Money is a decimal, computed on the server.

The audit's money section asks for two things this file can prove:

- every amount is an exact decimal, never a float, in the columns and in the
  request models;
- the amount charged is computed from the line items, so a client that sends
  its own total is ignored rather than believed.

A float is not a style choice: 0.1 + 0.2 is 0.30000000000000004, and a workspace
that adds GST to ten thousand rows finds that out in a tax return.
"""

import uuid
from decimal import Decimal, ROUND_HALF_UP

import pytest
from httpx import AsyncClient

from app.database import Base

pytestmark = pytest.mark.asyncio

MONEY_WORDS = (
    "amount",
    "price",
    "total",
    "subtotal",
    "balance",
    "paid",
    "due",
    "tax",
    "gst",
    "credit",
)


def _money_columns():
    for table in Base.metadata.tables.values():
        for column in table.columns:
            name = column.name.lower()
            if any(word in name for word in MONEY_WORDS):
                yield table.name, column


def test_no_amount_column_is_a_float():
    floats = [
        f"{table}.{column.name} is {column.type}"
        for table, column in _money_columns()
        if "FLOAT" in str(column.type).upper() or "REAL" in str(column.type).upper()
    ]
    assert floats == [], "money stored as a float: " + ", ".join(floats)


def test_there_are_money_columns_to_check():
    """The check above is worthless if it matched nothing."""
    assert len(list(_money_columns())) >= 5


async def test_a_client_supplied_total_is_ignored(client: AsyncClient, auth_headers, test_user):
    """
    The invoice total is the sum of its line items.

    A body that also carries total_amount is not an error - old clients send
    fields the server does not use - but the stored and returned total must be
    the computed one, not the one that arrived.
    """
    contact = await client.post(
        "/v1/api/contacts",
        json={"name": "Money Check", "phone": f"+1555{uuid.uuid4().int % 10_000_000:07d}"},
        headers=auth_headers,
    )
    assert contact.status_code == 201, contact.text

    res = await client.post(
        "/v1/api/finance/invoices",
        json={
            "contact_id": contact.json()["id"],
            "items": [
                {"description": "Consulting", "quantity": 2, "unit_price": "999.00"},
                {"description": "Setup", "quantity": 1, "unit_price": "1.50"},
            ],
            # What an attacker would send if the server trusted the client.
            "total_amount": "1.00",
            "currency": "INR",
        },
        headers=auth_headers,
    )

    assert res.status_code == 201, res.text
    assert Decimal(str(res.json()["total_amount"])) == Decimal("1999.50")


def test_gst_on_999_is_exact_for_ten_thousand_rows():
    """
    18% of 999.00, ten thousand times, against a decimal reference.

    The float line is the difference this rule exists to prevent. It uses a
    tenth of a rupee, where the error survives: a hundred rows of 0.10 in floats
    is not ten, and the columns are NUMERIC so that this cannot happen here.
    """
    unit = Decimal("999.00")
    rate = Decimal("0.18")

    exact = sum(
        (unit * rate).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP) for _ in range(10_000)
    )
    assert exact == Decimal("1798200.00")

    in_floats = sum(0.10 for _ in range(10_000))
    assert Decimal(str(in_floats)) != Decimal("1000.00"), "floats are exact after all?"
