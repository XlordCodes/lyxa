# app/api/record_attachments.py
"""
Documents filed against a contact or a company.

Uploading is `POST /v1/api/files`, where the type is taken from the bytes and the
size is capped; these routes file the result against a record. Reading is any
role's, because a customer's paperwork is part of the customer's record; filing
and unfiling are a member's.

A stranger's contact, a stranger's file and a made-up id all answer 404 with the
same words, and unfiling a document does not delete the stored file: another
record may carry it.
"""
from datetime import datetime
from typing import List, Optional

from fastapi import APIRouter, Depends, HTTPException, status
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from app.authentication.deps import get_current_user
from app.core.permissions import require_member, require_viewer
from app.database import get_db
from app.models.auth import User
from app.models.stored_file import StoredFile
from app.services import record_attachments

router = APIRouter()


class AttachmentIn(BaseModel):
    file_id: int = Field(..., description="The id POST /v1/api/files returned")


class AttachmentOut(BaseModel):
    file_id: int
    filename: str
    mime_type: str
    byte_size: int
    created_at: Optional[datetime] = None


def _out(link, stored: StoredFile) -> AttachmentOut:
    return AttachmentOut(
        file_id=stored.id,
        filename=stored.filename,
        mime_type=stored.mime_type,
        byte_size=stored.byte_size,
        created_at=link.created_at,
    )


def _rows(db: Session, tenant_id: int, entity: str, record_id: int) -> List[AttachmentOut]:
    links = record_attachments.list_for(db, tenant_id, entity, record_id)
    stored = {
        row.id: row
        for row in db.query(StoredFile)
        .filter(StoredFile.id.in_([link.file_id for link in links] or [0]))
        .all()
    }
    return [_out(link, stored[link.file_id]) for link in links if link.file_id in stored]


def _attach(db: Session, tenant_id: int, entity: str, record_id: int, file_id: int, user_id: int):
    try:
        link = record_attachments.attach(db, tenant_id, entity, record_id, file_id, user_id)
    except record_attachments.AttachmentRefused as refused:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(refused))
    stored = db.query(StoredFile).filter(StoredFile.id == link.file_id).one()
    return _out(link, stored)


@router.post(
    "/contacts/{contact_id}/attachments",
    response_model=AttachmentOut,
    status_code=status.HTTP_201_CREATED,
)
def attach_contact_file(
    contact_id: int,
    payload: AttachmentIn,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_member()),
):
    """File a document the workspace already stored against this contact."""
    return _attach(db, current_user.tenant_id, "contact", contact_id, payload.file_id, current_user.id)


@router.get("/contacts/{contact_id}/attachments", response_model=List[AttachmentOut])
def list_contact_files(
    contact_id: int,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_viewer()),
):
    """The documents filed against this contact, newest first."""
    try:
        return _rows(db, current_user.tenant_id, "contact", contact_id)
    except record_attachments.AttachmentRefused as refused:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(refused))


@router.delete("/contacts/{contact_id}/attachments/{file_id}", status_code=status.HTTP_204_NO_CONTENT)
def detach_contact_file(
    contact_id: int,
    file_id: int,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_member()),
):
    """Unfile a document. The stored file stays where it is."""
    try:
        record_attachments.detach(db, current_user.tenant_id, "contact", contact_id, file_id)
    except record_attachments.AttachmentRefused as refused:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(refused))


@router.post(
    "/companies/{company_id}/attachments",
    response_model=AttachmentOut,
    status_code=status.HTTP_201_CREATED,
)
def attach_company_file(
    company_id: int,
    payload: AttachmentIn,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_member()),
):
    """File a document the workspace already stored against this company."""
    return _attach(db, current_user.tenant_id, "company", company_id, payload.file_id, current_user.id)


@router.get("/companies/{company_id}/attachments", response_model=List[AttachmentOut])
def list_company_files(
    company_id: int,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_viewer()),
):
    """The documents filed against this company, newest first."""
    try:
        return _rows(db, current_user.tenant_id, "company", company_id)
    except record_attachments.AttachmentRefused as refused:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(refused))


@router.delete("/companies/{company_id}/attachments/{file_id}", status_code=status.HTTP_204_NO_CONTENT)
def detach_company_file(
    company_id: int,
    file_id: int,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_member()),
):
    """Unfile a document. The stored file stays where it is."""
    try:
        record_attachments.detach(db, current_user.tenant_id, "company", company_id, file_id)
    except record_attachments.AttachmentRefused as refused:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(refused))
