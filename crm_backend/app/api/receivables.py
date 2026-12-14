# app/api/receivables.py
"""
The receivables board: read-only, member only.

Member only because every row is an amount, and a viewer reads the workspace
without the ledger. Nothing here writes: no reminders, no dunning, no state
change of any kind, so the screen cannot disagree with the invoices it reads.
"""
from datetime import datetime
from typing import List, Optional

from fastapi import APIRouter, Depends
from pydantic import BaseModel
from sqlalchemy.orm import Session

from app.authentication.deps import get_current_user
from app.core.permissions import require_member
from app.database import get_db
from app.models.auth import User
from app.services import receivables

router = APIRouter()


class ReceivableRow(BaseModel):
    contact_id: int
    contact_name: Optional[str] = None
    phone: Optional[str] = None
    currency: str
    outstanding: str
    invoice_count: int
    oldest_days: int


class ReceivableTotal(BaseModel):
    currency: str
    outstanding: str


class ReceivablesBoard(BaseModel):
    rows: List[ReceivableRow]
    totals: List[ReceivableTotal]
    as_of: datetime


@router.get("/receivables", response_model=ReceivablesBoard)
def read_receivables(
    db: Session = Depends(get_db),
    current_user: User = Depends(require_member()),
):
    """
    What is owed, to whom, and for how long. Computed on every read.
    """
    computed = receivables.board(db, current_user.tenant_id)
    return ReceivablesBoard(
        rows=[
            ReceivableRow(
                contact_id=row["contact_id"],
                contact_name=row["contact_name"],
                phone=row["phone"],
                currency=row["currency"],
                outstanding=f"{row['outstanding']:.2f}",
                invoice_count=row["invoice_count"],
                oldest_days=row["oldest_days"],
            )
            for row in computed["rows"]
        ],
        totals=[
            ReceivableTotal(currency=total["currency"], outstanding=f"{total['outstanding']:.2f}")
            for total in computed["totals"]
        ],
        as_of=computed["as_of"],
    )
