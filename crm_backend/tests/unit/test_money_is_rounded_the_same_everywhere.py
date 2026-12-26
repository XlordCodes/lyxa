# Money is rounded the same way everywhere
#
# The class: **one rule, several spellings, drifted apart.** An amount here is
# paise - a Decimal with two places, rounded half up - and that was written four
# times: in the invoice issuer, the quote builder, the reminder email and the
# recurring schedule's total. Two of them rounded each line before adding and two
# added first and rounded once. For two lines of 0.5 at 10.01 those give 10.02 and
# 10.01, so a schedule and the invoice it issues could show different totals for
# the same lines, and a draft could change by a paisa when it was issued.
#
# The rule now lives in app/core/money.py and every money site imports it. These
# tests hold the rule and hold the imports, because the imports are the part that
# rots: the fifth spelling will be written by somebody who did not know there were
# four.
import ast
from decimal import Decimal
from pathlib import Path

import pytest

from app.core.money import line_total, money, sum_lines

BACKEND = Path(__file__).resolve().parents[2]


class Line:
    def __init__(self, quantity, unit_price):
        self.quantity = quantity
        self.unit_price = unit_price


def test_paise_are_rounded_half_up():
    assert money("1.005") == Decimal("1.01")
    assert money("2.675") == Decimal("2.68")
    assert money("10.004") == Decimal("10.00")
    assert money(Decimal("0.125")) == Decimal("0.13")


def test_a_line_is_rounded_before_it_is_added():
    # Two halves of 10.01 are 5.005 each: 5.01 + 5.01 is 10.02, not 10.01.
    assert line_total("0.5", "10.01") == Decimal("5.01")
    assert sum_lines([Line("0.5", "10.01"), Line("0.5", "10.01")]) == Decimal("10.02")


def test_the_sum_is_not_the_rounded_total_of_unrounded_lines():
    """
    The other rule, stated as a refusal.

    Adding first and rounding once gives 10.01, and that is the answer this module
    deliberately does not give: the printed lines would then add up to something
    other than the printed total.
    """
    unrounded = Decimal("0.5") * Decimal("10.01") + Decimal("0.5") * Decimal("10.01")

    assert money(unrounded) == Decimal("10.01")
    assert sum_lines([Line("0.5", "10.01"), Line("0.5", "10.01")]) == Decimal("10.02")


@pytest.mark.parametrize(
    "path",
    [
        "app/services/invoice_issue.py",
        "app/services/quote_service.py",
        "app/services/finance_service.py",
        "app/api/recurring.py",
        "app/services/invoice_reminder_email.py",
        "app/schemas/finance.py",
    ],
)
def test_every_money_site_imports_the_one_rule(path):
    """A money site that defines its own rounding is the drift starting again."""
    source = (BACKEND / path).read_text()
    assert "from app.core.money import" in source, path


@pytest.mark.parametrize(
    "path",
    [
        "app/services/invoice_issue.py",
        "app/services/quote_service.py",
        "app/services/finance_service.py",
        "app/api/recurring.py",
        "app/services/invoice_reminder_email.py",
    ],
)
def test_no_money_site_rounds_to_paise_on_its_own(path):
    """
    Rounding to paise is the shared function's job; anything else may round.

    The invoice issuer does quantize, to a whole paise, when it splits one rate's
    tax across the lines that carry it - a different question from what an amount
    is, and it belongs where the tax algorithm is. What must not come back is a
    site rounding to 0.01 for itself.
    """
    tree = ast.parse((BACKEND / path).read_text())
    for node in ast.walk(tree):
        if not isinstance(node, ast.Call):
            continue
        name = getattr(node.func, "attr", getattr(node.func, "id", ""))
        if name != "quantize" or not node.args:
            continue
        target = ast.unparse(node.args[0])
        assert "0.01" not in target, f"{path} rounds an amount to paise itself"
