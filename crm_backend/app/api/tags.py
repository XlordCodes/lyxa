# app/api/tags.py
"""
Tags on contacts and deals.

Reading is any role's: a label is part of the record. Putting one on, taking one
off and removing a label from the workspace are a member's, because they change
what everybody's list says.

A stranger's record and a made-up id answer the same 404 with the same words, and
removing a label does not touch the records that carried it.
"""
from datetime import datetime
from typing import List, Optional

from fastapi import APIRouter, Depends, HTTPException, Response, status
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from app.core.permissions import require_member, require_viewer
from app.database import get_db
from app.models.auth import User
from app.services import tags as tag_service

router = APIRouter()


class TagIn(BaseModel):
    name: str = Field(..., description="The label as the person typed it")


class TagOut(BaseModel):
    id: int
    name: str


class TagCountOut(TagOut):
    count: int = Field(..., description="How many records carry this tag")


class TagOnRecordIn(BaseModel):
    """Either the id of a tag the workspace already has, or a name to add."""

    tag_id: Optional[int] = None
    name: Optional[str] = None


def _out(tag) -> TagOut:
    return TagOut(id=tag.id, name=tag.name)


def _refused(exc: Exception) -> HTTPException:
    """The service says which kind of refusal it is; the route does not guess."""
    return HTTPException(
        status_code=getattr(exc, "status_code", status.HTTP_400_BAD_REQUEST), detail=str(exc)
    )


@router.get("/tags", response_model=List[TagCountOut])
def list_tags(
    db: Session = Depends(get_db),
    current_user: User = Depends(require_viewer()),
):
    """Every label in the workspace, with how many records carry it."""
    return [
        TagCountOut(id=row["tag"].id, name=row["tag"].name, count=row["count"])
        for row in tag_service.listing(db, current_user.tenant_id)
    ]


@router.post("/tags", response_model=TagOut, status_code=status.HTTP_201_CREATED)
def create_tag(
    payload: TagIn,
    response: Response,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_member()),
):
    """
    Create a label, or answer with the one this workspace already has.

    A second "chennai" is not an error to a person who typed it; it is the same
    label. The 201 says new and the 200 says it was already there, so a screen can
    tell the difference without a second request.
    """
    try:
        tag, created = tag_service.create(db, current_user.tenant_id, payload.name, current_user.id)
    except tag_service.TagRefused as refused:
        raise _refused(refused)
    if not created:
        response.status_code = status.HTTP_200_OK
    return _out(tag)


@router.delete("/tags/{tag_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_tag(
    tag_id: int,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_member()),
):
    """Remove a label from the workspace. The records that carried it stay."""
    try:
        tag_service.delete(db, current_user.tenant_id, tag_id)
    except tag_service.TagRefused as refused:
        raise _refused(refused)
    return Response(status_code=status.HTTP_204_NO_CONTENT)


def _tags_on(db: Session, tenant_id: int, entity: str, record_id: int) -> List[TagOut]:
    try:
        return [_out(tag) for tag in tag_service.for_record(db, tenant_id, entity, record_id)]
    except tag_service.TagRefused as refused:
        raise _refused(refused)


def _put_on(
    db: Session,
    tenant_id: int,
    user_id: int,
    entity: str,
    record_id: int,
    payload: TagOnRecordIn,
):
    try:
        tag, _new = tag_service.attach(
            db,
            tenant_id,
            entity,
            record_id,
            name=payload.name,
            tag_id=payload.tag_id,
            user_id=user_id,
        )
    except tag_service.TagRefused as refused:
        raise _refused(refused)
    return _out(tag)


def _take_off(db: Session, tenant_id: int, entity: str, record_id: int, tag_id: int):
    """
    Take a label off a record.

    A record that is not this workspace's is a 404 rather than a 204: 204 says the
    id is real and the label was there, which is a fact about somebody else's
    workspace.
    """
    try:
        tag_service.detach(db, tenant_id, entity, record_id, tag_id)
    except tag_service.TagRefused as refused:
        raise _refused(refused)
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.get("/contacts/{contact_id}/tags", response_model=List[TagOut])
def contact_tags(
    contact_id: int,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_viewer()),
):
    """The labels on one customer."""
    return _tags_on(db, current_user.tenant_id, "contact", contact_id)


@router.post(
    "/contacts/{contact_id}/tags", response_model=TagOut, status_code=status.HTTP_201_CREATED
)
def tag_contact(
    contact_id: int,
    payload: TagOnRecordIn,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_member()),
):
    """Put a label on a customer, creating it if the workspace has not used it."""
    return _put_on(db, current_user.tenant_id, current_user.id, "contact", contact_id, payload)


@router.delete("/contacts/{contact_id}/tags/{tag_id}", status_code=status.HTTP_204_NO_CONTENT)
def untag_contact(
    contact_id: int,
    tag_id: int,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_member()),
):
    """Take a label off a customer."""
    return _take_off(db, current_user.tenant_id, "contact", contact_id, tag_id)


@router.get("/deals/{deal_id}/tags", response_model=List[TagOut])
def deal_tags(
    deal_id: int,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_viewer()),
):
    """The labels on one deal."""
    return _tags_on(db, current_user.tenant_id, "deal", deal_id)


@router.post("/deals/{deal_id}/tags", response_model=TagOut, status_code=status.HTTP_201_CREATED)
def tag_deal(
    deal_id: int,
    payload: TagOnRecordIn,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_member()),
):
    """Put a label on a deal, creating it if the workspace has not used it."""
    return _put_on(db, current_user.tenant_id, current_user.id, "deal", deal_id, payload)


@router.delete("/deals/{deal_id}/tags/{tag_id}", status_code=status.HTTP_204_NO_CONTENT)
def untag_deal(
    deal_id: int,
    tag_id: int,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_member()),
):
    """Take a label off a deal."""
    return _take_off(db, current_user.tenant_id, "deal", deal_id, tag_id)
