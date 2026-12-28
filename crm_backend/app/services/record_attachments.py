# app/services/record_attachments.py
"""
Module: Record Attachments
Context: Filing a stored document against a contact or a company.

The file itself is stored once by `file_store`; this only records that it belongs
to a record. Two rules, both the answer to a way this goes wrong:

- **The record and the file must both be this workspace's.** A link to somebody
  else's contact or somebody else's file is a 404, the same answer a made-up id
  gets, because the difference tells a stranger which ids are real.
- **One link per record and file.** Attaching the same document twice would show
  it twice and deleting one link would leave the other behind.
"""

from typing import List, Optional

from sqlalchemy.orm import Session

from app.models.company import Company
from app.models.crm import Contact
from app.models.record_attachment import RecordAttachment
from app.models.stored_file import StoredFile

#: The record types a document can be filed against. A closed pair.
ENTITIES = ("contact", "company")


class AttachmentRefused(Exception):
    """The record or the file is not this workspace's, or the pair is not valid."""


def _model(entity: str):
    if entity == "contact":
        return Contact
    if entity == "company":
        return Company
    raise AttachmentRefused("That is not a record type a document can be filed against.")


def _record(db: Session, tenant_id: int, entity: str, record_id: int):
    model = _model(entity)
    record = (
        db.query(model)
        .filter(
            model.id == record_id,
            model.tenant_id == tenant_id,
            model.deleted_at.is_(None),
        )
        .first()
    )
    if record is None:
        raise AttachmentRefused("Record not found")
    return record


def attach(
    db: Session,
    tenant_id: int,
    entity: str,
    record_id: int,
    file_id: int,
    uploaded_by: Optional[int] = None,
) -> RecordAttachment:
    """File one stored document against one record, once."""
    _record(db, tenant_id, entity, record_id)

    stored = (
        db.query(StoredFile)
        .filter(StoredFile.id == file_id, StoredFile.tenant_id == tenant_id)
        .first()
    )
    if stored is None:
        raise AttachmentRefused("File not found")

    existing = (
        db.query(RecordAttachment)
        .filter(
            RecordAttachment.tenant_id == tenant_id,
            RecordAttachment.entity == entity,
            RecordAttachment.record_id == record_id,
            RecordAttachment.file_id == file_id,
        )
        .first()
    )
    if existing is not None:
        # One link per pair: attaching again is the same fact, not a second one.
        return existing

    link = RecordAttachment(
        tenant_id=tenant_id,
        entity=entity,
        record_id=record_id,
        file_id=file_id,
        created_by=uploaded_by,
    )
    db.add(link)
    db.commit()
    db.refresh(link)
    return link


def list_for(
    db: Session, tenant_id: int, entity: str, record_id: int
) -> List[RecordAttachment]:
    """The documents filed against this record, newest first."""
    _record(db, tenant_id, entity, record_id)
    return (
        db.query(RecordAttachment)
        .filter(
            RecordAttachment.tenant_id == tenant_id,
            RecordAttachment.entity == entity,
            RecordAttachment.record_id == record_id,
        )
        .order_by(RecordAttachment.created_at.desc(), RecordAttachment.id.desc())
        .all()
    )


def detach(db: Session, tenant_id: int, entity: str, record_id: int, file_id: int) -> None:
    """
    Unfile a document. The stored file itself stays: another record may carry it.

    A link that is not there answers like a record that is not there, for the same
    reason as everywhere else.
    """
    _record(db, tenant_id, entity, record_id)
    link = (
        db.query(RecordAttachment)
        .filter(
            RecordAttachment.tenant_id == tenant_id,
            RecordAttachment.entity == entity,
            RecordAttachment.record_id == record_id,
            RecordAttachment.file_id == file_id,
        )
        .first()
    )
    if link is None:
        raise AttachmentRefused("File not found")
    db.delete(link)
    db.commit()
