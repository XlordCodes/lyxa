# app/services/tags.py
"""
Module: Tags
Context: Labelling contacts and deals.

A tag is a decision somebody made about a record, so this module is deliberately
small: find the label, put it on the record, take it off, list what is on it. The
rules it holds are the ones a label has to have to be worth trusting.

- **One name is one tag, whatever case it was typed in.** "Chennai" and "chennai"
  are the same label to the person reading the list. The service looks the name up
  case-insensitively and reuses the row rather than failing, because the intent is
  "give this record this label", not "create a label".
- **Attaching twice is the same fact.** The second attach returns the existing
  link instead of a 409: a person who presses the chip twice meant one label.
- **A record from another workspace is a 404 with the same words a made-up id
  gets.** The difference would tell a stranger which ids are real.
- **Deleting a tag deletes its links, not the records.** A label is not part of the
  record it sits on.
"""

from typing import Dict, Iterable, List, Optional, Tuple

from sqlalchemy import func
from sqlalchemy.orm import Session

from app.models.company import Company
from app.models.crm import Contact, Deal
from app.models.tag import MAX_TAG_NAME, TAG_ENTITIES, Tag, TagLink


class TagRefused(Exception):
    """
    A tag request the service will not carry out.

    The status belongs with the fact, not with whichever route noticed it: a name
    that cannot be a label is a 400 wherever it is typed, and a record that is not
    this workspace's is a 404 with the same words a made-up id gets.
    """

    status_code = 400


class TagNotFound(TagRefused):
    """The record or the label is not this workspace's, or does not exist."""

    status_code = 404


def normalise(name: Optional[str]) -> str:
    """
    The name as it will be stored: trimmed, inner runs of spaces collapsed.

    Empty is refused here rather than at the route, so a caller that builds a tag
    from an import row gets the same rule as one that builds it from a form.
    """
    collapsed = " ".join((name or "").split())
    if not collapsed:
        raise TagRefused("A tag needs a name.")
    if len(collapsed) > MAX_TAG_NAME:
        raise TagRefused(f"A tag name is at most {MAX_TAG_NAME} characters.")
    return collapsed


def _model(entity: str):
    if entity == "contact":
        return Contact
    if entity == "deal":
        return Deal
    raise TagRefused("That is not a record type a tag can go on.")


def _record(db: Session, tenant_id: int, entity: str, record_id: int):
    """The record, or a refusal - never a link to somebody else's row."""
    model = _model(entity)
    query = db.query(model).filter(model.id == record_id, model.tenant_id == tenant_id)
    if hasattr(model, "deleted_at"):
        query = query.filter(model.deleted_at.is_(None))
    record = query.first()
    if record is None:
        raise TagNotFound("Record not found")
    return record


def find(db: Session, tenant_id: int, name: str) -> Optional[Tag]:
    """The workspace's tag with this name, whatever the case."""
    return (
        db.query(Tag)
        .filter(Tag.tenant_id == tenant_id, func.lower(Tag.name) == normalise(name).lower())
        .first()
    )


def create(
    db: Session, tenant_id: int, name: str, user_id: Optional[int] = None
) -> Tuple[Tag, bool]:
    """
    The tag with this name, creating it if this workspace has not used it before.

    Returns the tag and whether it was new, because a screen says "tag added" for
    one and "label already exists" for the other.
    """
    cleaned = normalise(name)
    existing = find(db, tenant_id, cleaned)
    if existing is not None:
        return existing, False

    tag = Tag(tenant_id=tenant_id, name=cleaned, created_by=user_id)
    db.add(tag)
    db.commit()
    db.refresh(tag)
    return tag, True


def attach(
    db: Session,
    tenant_id: int,
    entity: str,
    record_id: int,
    name: Optional[str] = None,
    tag_id: Optional[int] = None,
    user_id: Optional[int] = None,
) -> Tuple[Tag, bool]:
    """
    Put a tag on a record, creating the tag if it is new. Returns it and whether
    the link was new.

    Takes either a name or an id: a screen that offers the workspace's tags sends
    the id, and a screen that lets somebody type a new one sends the name.
    """
    _record(db, tenant_id, entity, record_id)

    if tag_id is not None:
        tag = db.query(Tag).filter(Tag.id == tag_id, Tag.tenant_id == tenant_id).first()
        if tag is None:
            raise TagNotFound("Tag not found")
    elif name is not None:
        tag, _created = create(db, tenant_id, name, user_id)
    else:
        raise TagRefused("Say which tag to put on this record.")

    existing = (
        db.query(TagLink)
        .filter(
            TagLink.tenant_id == tenant_id,
            TagLink.tag_id == tag.id,
            TagLink.entity == entity,
            TagLink.record_id == record_id,
        )
        .first()
    )
    if existing is not None:
        return tag, False

    db.add(
        TagLink(
            tenant_id=tenant_id,
            tag_id=tag.id,
            entity=entity,
            record_id=record_id,
            created_by=user_id,
        )
    )
    db.commit()
    return tag, True


def detach(db: Session, tenant_id: int, entity: str, record_id: int, tag_id: int) -> bool:
    """
    Take a tag off a record. Returns whether anything was there to take off.

    The record is checked first for the same reason as the read: 204 on a
    stranger's record id says the id is real.
    """
    _record(db, tenant_id, entity, record_id)
    removed = (
        db.query(TagLink)
        .filter(
            TagLink.tenant_id == tenant_id,
            TagLink.tag_id == tag_id,
            TagLink.entity == entity,
            TagLink.record_id == record_id,
        )
        .delete(synchronize_session=False)
    )
    db.commit()
    return bool(removed)


def delete(db: Session, tenant_id: int, tag_id: int) -> None:
    """Remove a label from the workspace, and from every record carrying it."""
    tag = db.query(Tag).filter(Tag.id == tag_id, Tag.tenant_id == tenant_id).first()
    if tag is None:
        raise TagNotFound("Tag not found")
    db.query(TagLink).filter(
        TagLink.tenant_id == tenant_id, TagLink.tag_id == tag_id
    ).delete(synchronize_session=False)
    db.delete(tag)
    db.commit()


def for_record(db: Session, tenant_id: int, entity: str, record_id: int) -> List[Tag]:
    """
    The tags on one record, in the order they were added.

    The record is checked first: a stranger's id must answer 404 rather than an
    empty list, because an empty list says "this record exists and has no tags",
    and that is a fact about somebody else's workspace.
    """
    _record(db, tenant_id, entity, record_id)
    return (
        db.query(Tag)
        .join(TagLink, TagLink.tag_id == Tag.id)
        .filter(
            TagLink.tenant_id == tenant_id,
            TagLink.entity == entity,
            TagLink.record_id == record_id,
        )
        .order_by(TagLink.id)
        .all()
    )


def listing(db: Session, tenant_id: int) -> List[Dict]:
    """
    Every tag in the workspace with how many records carry it.

    The count is what makes this list usable as a filter: a tag nobody uses is a
    tag somebody meant to remove.
    """
    rows = (
        db.query(Tag, func.count(TagLink.id))
        .outerjoin(TagLink, TagLink.tag_id == Tag.id)
        .filter(Tag.tenant_id == tenant_id)
        .group_by(Tag.id)
        .order_by(func.lower(Tag.name))
        .all()
    )
    return [{"tag": tag, "count": count} for tag, count in rows]


def records_carrying(db: Session, tenant_id: int, entity: str, tag_id: int) -> List[int]:
    """
    The ids of the records carrying one tag.

    Returned as ids rather than rows: the caller already knows which list it is
    filtering, and asking for the whole contact here would be a second copy of a
    query the list screen has already built.
    """
    if entity not in TAG_ENTITIES:
        raise TagRefused("That is not a record type a tag can go on.")
    return [
        row[0]
        for row in db.query(TagLink.record_id)
        .filter(
            TagLink.tenant_id == tenant_id,
            TagLink.entity == entity,
            TagLink.tag_id == tag_id,
        )
        .all()
    ]
