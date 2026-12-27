# app/api/price_book.py
"""
The prices a workspace sells at.

Reading the list is any role's: a form offering what the business sells needs it.
Changing a price is a member's, because a price is what the business charges, not
a preference. Removing an item is a soft delete - a quote priced from it has to
keep reading as what it was priced at.
"""
from datetime import datetime, timezone
from decimal import Decimal
from typing import List, Optional

from fastapi import APIRouter, Depends, HTTPException, status
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy.orm import Session

from app.authentication.deps import get_current_user
from app.core.permissions import require_member, require_viewer
from app.database import get_db
from app.models.auth import User
from app.models.price_book import PriceBookItem
from app.services import price_book

router = APIRouter()


class PriceBookItemOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    name: str
    sku: Optional[str] = None
    unit_price: Decimal
    tax_rate_bp: int
    unit: Optional[str] = None
    hsn_sac: Optional[str] = None


class PriceBookItemIn(BaseModel):
    name: str = Field(..., min_length=1, max_length=200)
    sku: Optional[str] = Field(None, max_length=64)
    unit_price: Decimal = Field(..., ge=0)
    tax_rate_bp: int = Field(0, ge=0, le=10000)
    unit: Optional[str] = Field(None, max_length=16)
    hsn_sac: Optional[str] = Field(None, max_length=8)


class PriceBookItemDeleted(BaseModel):
    status: str


@router.get("", response_model=List[PriceBookItemOut])
def list_prices(
    db: Session = Depends(get_db),
    current_user: User = Depends(require_viewer()),
):
    """Everything this workspace sells, by name."""
    return price_book.live(db, current_user.tenant_id).order_by(PriceBookItem.name).all()


@router.post("", response_model=PriceBookItemOut, status_code=status.HTTP_201_CREATED)
def create_price(
    payload: PriceBookItemIn,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_member()),
):
    """
    Add something the workspace sells.

    A code already in use is a conflict rather than a second row with the same
    code: which one a quote line got would be a coin toss.
    """
    sku = (payload.sku or "").strip() or None
    if sku is not None:
        existing = price_book.live(db, current_user.tenant_id).filter(
            PriceBookItem.sku == sku
        ).first()
        if existing is not None:
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail="This workspace already sells something with that code.",
            )

    item = PriceBookItem(
        tenant_id=current_user.tenant_id,
        name=payload.name.strip(),
        sku=sku,
        unit_price=payload.unit_price,
        tax_rate_bp=payload.tax_rate_bp,
        unit=payload.unit,
        hsn_sac=payload.hsn_sac,
    )
    db.add(item)
    db.commit()
    db.refresh(item)
    return item


@router.patch("/{item_id}", response_model=PriceBookItemOut)
def change_price(
    item_id: int,
    payload: PriceBookItemIn,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_member()),
):
    """Change what something costs. Quotes already written keep the price they were written at."""
    item = price_book.item_for(db, current_user.tenant_id, item_id)
    if item is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Price book item not found")

    sku = (payload.sku or "").strip() or None
    if sku is not None and sku != item.sku:
        clash = price_book.live(db, current_user.tenant_id).filter(
            PriceBookItem.sku == sku, PriceBookItem.id != item.id
        ).first()
        if clash is not None:
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail="This workspace already sells something with that code.",
            )

    item.name = payload.name.strip()
    item.sku = sku
    item.unit_price = payload.unit_price
    item.tax_rate_bp = payload.tax_rate_bp
    item.unit = payload.unit
    item.hsn_sac = payload.hsn_sac
    db.add(item)
    db.commit()
    db.refresh(item)
    return item


@router.delete("/{item_id}", response_model=PriceBookItemDeleted)
def remove_price(
    item_id: int,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_member()),
):
    """Stop selling something. Quotes already priced from it keep their price."""
    item = price_book.item_for(db, current_user.tenant_id, item_id)
    if item is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Price book item not found")
    item.deleted_at = datetime.now(timezone.utc)
    db.add(item)
    db.commit()
    return PriceBookItemDeleted(status="deleted")
