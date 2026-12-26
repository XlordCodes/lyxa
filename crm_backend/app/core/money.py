"""
Money arithmetic, in one place.

An amount in this product is paise: a Decimal with two places, rounded half up.
That rule was spelled in four places - the invoice issuer, the quote builder, the
reminder email and the recurring schedule's total - and they did not agree. Two
rounded each line before adding and two added first and rounded once, which for a
line of 0.5 at 10.01 gives 10.02 and 10.01. A schedule and the invoice it issues
could therefore show different totals for the same lines, and neither is wrong by
its own rule.

The rule here is the invoice's, because the invoice is the document the customer
keeps: round each line to paise, then add the lines. Rounding only the sum would
let the printed lines add up to something other than the printed total, which is
the first thing a buyer checking a GST invoice does.
"""

from decimal import Decimal, ROUND_HALF_UP
from typing import Any, Iterable

PAISE = Decimal("0.01")


def money(value: Any) -> Decimal:
    """An amount rounded to paise, half up."""
    return Decimal(str(value)).quantize(PAISE, rounding=ROUND_HALF_UP)


def line_total(quantity: Any, unit_price: Any) -> Decimal:
    """What one line is worth: the quantity times the price, in paise."""
    return money(Decimal(str(quantity)) * Decimal(str(unit_price)))


def sum_lines(lines: Iterable[Any]) -> Decimal:
    """
    The sum of some lines, each rounded to paise first.

    Takes anything with ``quantity`` and ``unit_price`` - a schema item, a stored
    row, a schedule item - so a caller does not have to convert to use the rule.
    """
    return sum(
        (line_total(line.quantity, line.unit_price) for line in lines),
        start=Decimal("0"),
    )
