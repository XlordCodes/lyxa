# app/api/imports.py
"""
Importing contacts and companies from a spreadsheet.

Two calls, one contract: preview says what would happen to every row, commit
does exactly that and reports the same list back. The person approves a list
they have seen, not a file they hope about.
"""

from typing import Any, Dict, List, Optional

from fastapi import APIRouter, Depends, HTTPException, status
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from app.database import get_db
from app.models.auth import User
from app.core.permissions import require_member, require_viewer
from app.services import import_service

router = APIRouter()

MAX_ROWS = 5000


class ImportRequest(BaseModel):
    """One file's rows, already parsed, and how their columns map to ours."""
    entity: str = Field(..., description="contacts or companies")
    rows: List[Dict[str, Any]] = Field(..., description="One object per row, keyed by column heading")
    mapping: Optional[Dict[str, str]] = Field(
        default=None,
        description="Our field -> the column it comes from. Omitted, the column headings are matched by name.",
    )


class RowDecision(BaseModel):
    row: int
    action: str
    reason: Optional[str] = None
    name: str = ""
    matched_id: Optional[int] = None
    matched_row: Optional[int] = None


class ImportPreview(BaseModel):
    entity: str
    received: int
    would_create: int
    duplicates: int
    invalid: int
    rows: List[RowDecision]


class ImportResult(BaseModel):
    entity: str
    received: int
    created: int
    duplicates_skipped: int
    invalid_skipped: int
    linked_to_company: int = 0
    rows: List[RowDecision]


def _decisions(db: Session, tenant_id: int, payload: ImportRequest):
    if len(payload.rows) > MAX_ROWS:
        raise HTTPException(
            status_code=status.HTTP_413_REQUEST_ENTITY_TOO_LARGE,
            detail=f"A file of at most {MAX_ROWS} rows at a time. Split this one and import it in parts.",
        )
    try:
        return import_service.review(db, tenant_id, payload.entity, payload.rows, payload.mapping)
    except import_service.UnknownEntity as exc:
        # The answer names what can be imported, because "422" alone leaves the
        # caller guessing which word was wrong.
        raise HTTPException(status_code=status.HTTP_422_UNPROCESSABLE_ENTITY, detail=str(exc))


def _rows(decisions) -> List[RowDecision]:
    return [
        RowDecision(
            row=decision["row"],
            action=decision["action"],
            reason=decision.get("reason"),
            name=decision.get("name") or "",
            matched_id=decision.get("matched_id"),
            matched_row=decision.get("matched_row"),
        )
        for decision in decisions
    ]


@router.post("/preview", response_model=ImportPreview)
def preview_import(
    payload: ImportRequest,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_viewer()),
):
    """
    What this file would do, row by row, without writing anything.

    Nothing is created here, so a viewer can look before asking a member to
    apply it.
    """
    decisions = _decisions(db, current_user.tenant_id, payload)
    counts = import_service.summarise(decisions)
    return ImportPreview(
        entity=payload.entity,
        received=len(payload.rows),
        would_create=counts["create"],
        duplicates=counts["duplicate"],
        invalid=counts["invalid"],
        rows=_rows(decisions),
    )


@router.post("/commit", response_model=ImportResult)
def commit_import(
    payload: ImportRequest,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_member()),
):
    """
    Apply the file and report every row's outcome, including the ones skipped.

    The review runs again on this request rather than trusting a list the client
    sends back, so two people importing the same file at once cannot both create
    the same customer.
    """
    decisions = _decisions(db, current_user.tenant_id, payload)
    counts = import_service.apply(db, current_user.tenant_id, current_user.id, payload.entity, decisions)
    return ImportResult(
        entity=payload.entity,
        received=len(payload.rows),
        created=counts["created"],
        duplicates_skipped=counts["duplicate"],
        invalid_skipped=counts["invalid"],
        linked_to_company=counts["linked_to_company"],
        rows=_rows(decisions),
    )
