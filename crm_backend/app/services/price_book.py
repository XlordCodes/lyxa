# app/services/price_book.py
"""
Module: Price Book
Context: What a line costs when the line names something the workspace sells.

A line that names a book item takes its price, its tax rate, its unit and its HSN
code from the book. What it does not do is quietly replace the number the caller
sent: a quote whose total changed without anybody being told is the same failure
as a silent setting, and the person who typed the price would find out from the
customer. So a line whose price disagrees with the book is refused, with both
numbers in the message, and the caller sends it again deliberately.
"""

from decimal import Decimal
from typing import Optional

from sqlalchemy.orm import Session

from app.models.price_book import PriceBookItem


class PriceRefused(Exception):
    """A line that names a price the book does not agree with."""

    def __init__(self, item: str, sent: Decimal, book: Decimal) -> None:
        super().__init__(
            f"{item} is priced at {book} in the price book, and this line says {sent}. "
            "Send the line again with the book's price, or change the book."
        )
        self.item = item
        self.sent = sent
        self.book = book


def live(db: Session, tenant_id: int):
    """The items this workspace sells, as it currently prices them."""
    return db.query(PriceBookItem).filter(
        PriceBookItem.tenant_id == tenant_id,
        PriceBookItem.deleted_at.is_(None),
    )


def item_for(db: Session, tenant_id: int, item_id: int) -> Optional[PriceBookItem]:
    """One live item of this workspace's, or None if it is not one of theirs."""
    return live(db, tenant_id).filter(PriceBookItem.id == item_id).first()


def resolve(db: Session, tenant_id: int, line) -> Optional[dict]:
    """
    The book's values for a line that names an item, or None when it names none.

    One resolver, used by quotes and by invoices: a line priced from the book is
    priced the same way whichever document it is on, and the refusal reads the
    same in both places.
    """
    item_id = getattr(line, "price_book_item_id", None)
    if not item_id:
        return None

    item = item_for(db, tenant_id, item_id)
    if item is None:
        # Another workspace's item, a deleted one, or one that never existed: all
        # the same answer, because the difference is not the caller's business.
        raise LookupError("That price book item is not one this workspace can use.")

    sent = Decimal(str(line.unit_price))
    if sent != Decimal(item.unit_price):
        raise PriceRefused(item.name, sent, Decimal(item.unit_price))

    return {
        "unit_price": Decimal(item.unit_price),
        "tax_rate_bp": int(item.tax_rate_bp or 0),
        "unit": item.unit or getattr(line, "unit", None),
        "hsn_sac": item.hsn_sac or getattr(line, "hsn_sac", None),
    }


def price_line(db: Session, tenant_id: int, line) -> None:
    """
    Fill a line in place from the book, or refuse it.

    For the callers whose line is a mutable object; the invoice's line is a named
    tuple and rebuilds itself from the same `resolve`.
    """
    values = resolve(db, tenant_id, line)
    if values is None:
        return
    line.unit_price = values["unit_price"]
    line.tax_rate_bp = values["tax_rate_bp"]
    if values["unit"]:
        line.unit = values["unit"]
    if values["hsn_sac"]:
        line.hsn_sac = values["hsn_sac"]
