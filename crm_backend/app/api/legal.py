# app/api/legal.py
"""
The documents a signup has to accept, and what this person accepted.

Read-only from the product's side: the text of the terms and the privacy notice
lives in the frontend, dropped in from the operator's legal pack, and this route
says which version is current so the signup screen can show it and send it back.
"""
from datetime import datetime
from typing import List, Optional

from fastapi import APIRouter, Depends
from pydantic import BaseModel
from sqlalchemy.orm import Session

from app.authentication.deps import get_current_user
from app.core.permissions import require_viewer
from app.database import get_db
from app.models.auth import User
from app.services import legal

router = APIRouter()


class LegalDocumentRow(BaseModel):
    document: str
    version: str
    published: bool


class AcceptanceRow(BaseModel):
    document: str
    version: str
    published: bool
    accepted_at: datetime


@router.get("/documents", response_model=List[LegalDocumentRow])
def list_documents():
    """
    What a signup has to accept, and at which version.

    Public on purpose: the signup screen has no session yet, and knowing which
    version of the terms is current is not private.
    """
    return legal.describe()


@router.get("/acceptances", response_model=List[AcceptanceRow])
def my_acceptances(
    db: Session = Depends(get_db),
    current_user: User = Depends(require_viewer()),
):
    """What this person accepted, so a workspace can show it rather than claim it."""
    return [
        AcceptanceRow(
            document=row.document,
            version=row.version,
            published=row.published,
            accepted_at=row.accepted_at,
        )
        for row in legal.for_user(
            db, tenant_id=current_user.tenant_id, user_id=current_user.id
        )
    ]
