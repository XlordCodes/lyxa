# app/services/deal_notes_service.py
"""
Module: Deal Notes and Files
Context: What was said about this deal, and what came with it

A deal screen has two panels that are not fields: the running note ("called him,
he wants it after Diwali") and the documents that came with it (a quote PDF, a
signed PO, a photo of the site). Neither is a column on deals, and neither is a
second table of its own shape.

Notes are rows on ``activities`` with channel 'note'. That table already holds
every channel a customer was talked to on, and a note typed on a deal is the
same kind of thing as an email: it happened at a time, someone wrote it, and it
belongs to a customer. ``activities.deal_id`` is what makes it belong to *this*
deal rather than to the customer's record, where the next deal on the same
customer would read it as its own.

Files are rows on ``stored_files`` - the store expense receipts already use,
which sniffs the bytes, refuses anything that is not a PDF, PNG or JPEG, and
refuses a name that disagrees with the bytes. ``deal_attachments`` is only the
link, so this product keeps one file store rather than one per feature.

Whose customer a note is about comes from ``deal_identity.resolve``, never from
reading ``lead_id`` or ``contact_id`` here. That is the same rule as clock.py:
one definition, read everywhere.
"""

from datetime import datetime, timezone
from typing import List, Optional, Tuple

from sqlalchemy.orm import Session

from app.core.errors import Refusal
from app.models.activity import Activity
from app.models.crm import Deal
from app.models.deal_attachment import DealAttachment
from app.models.stored_file import StoredFile
from app.services import deal_identity, file_store

#: A note is a sentence or a paragraph, not a document. The cap is here rather
#: than in the database because the database column is text and the refusal
#: should say something a person can act on.
MAX_NOTE_CHARS = 5000


def _deal(db: Session, tenant_id: int, deal_id: int) -> Deal:
    deal = (
        db.query(Deal)
        .filter(Deal.id == deal_id, Deal.tenant_id == tenant_id)
        .first()
    )
    if deal is None:
        # Same wording whether it does not exist or belongs to someone else: a
        # different answer for each would let a workspace enumerate another's.
        raise Refusal(f"No deal with id {deal_id} in this workspace.", status_code=404)
    return deal


def _customer_contact_id(db: Session, deal: Deal) -> Optional[int]:
    """Whose deal it is, through the one resolver."""
    deal_identity.resolve(db, [deal])
    return deal_identity.owner_contact_id(deal)


def add_note(
    db: Session,
    tenant_id: int,
    deal_id: int,
    body: str,
    *,
    author_id: Optional[int] = None,
    occurred_at: Optional[datetime] = None,
) -> Activity:
    """Write one note about a deal, on the deal and on the customer behind it."""
    text = (body or "").strip()
    if not text:
        raise Refusal("A note needs something in it.")
    if len(text) > MAX_NOTE_CHARS:
        raise Refusal(
            f"That note is {len(text)} characters. A note is capped at "
            f"{MAX_NOTE_CHARS}; attach the long version as a file instead."
        )

    deal = _deal(db, tenant_id, deal_id)
    contact_id = _customer_contact_id(db, deal)

    row = Activity(
        tenant_id=tenant_id,
        channel="note",
        direction="internal",
        occurred_at=occurred_at or datetime.now(timezone.utc),
        body=text,
        deal_id=deal.id,
        contact_id=contact_id,
        # The author is data about the note, not a foreign key the assistant
        # reads; the row keeps who typed it when we know.
        participants=[{"role": "author", "user_id": author_id}] if author_id else None,
    )
    db.add(row)
    db.commit()
    db.refresh(row)
    return row


def list_notes(db: Session, tenant_id: int, deal_id: int, limit: int = 50) -> List[Activity]:
    """What was written about this deal, most recent first."""
    _deal(db, tenant_id, deal_id)
    return (
        db.query(Activity)
        .filter(
            Activity.tenant_id == tenant_id,
            Activity.deal_id == deal_id,
            Activity.channel == "note",
        )
        .order_by(Activity.occurred_at.desc(), Activity.id.desc())
        .limit(max(1, min(limit, 200)))
        .all()
    )


def attach_file(
    db: Session,
    tenant_id: int,
    deal_id: int,
    file_id: int,
    *,
    uploaded_by: Optional[int] = None,
) -> Tuple[DealAttachment, StoredFile]:
    """Link a file the workspace already stored to a deal.

    Uploading is POST /files and it stays the only place a file enters this
    product: it is where the type is taken from the bytes, the size is capped and
    the refusal says what was refused. This links the result, so the safety story
    is written once. Attaching the same file to the same deal twice is one link.
    """
    deal = _deal(db, tenant_id, deal_id)
    stored = (
        db.query(StoredFile)
        .filter(StoredFile.id == file_id, StoredFile.tenant_id == tenant_id)
        .first()
    )
    if stored is None:
        # Not this workspace's file, or no such file: one answer for both.
        raise Refusal(f"No file with id {file_id} in this workspace.", status_code=404)

    existing = (
        db.query(DealAttachment)
        .filter(
            DealAttachment.tenant_id == tenant_id,
            DealAttachment.deal_id == deal.id,
            DealAttachment.file_id == stored.id,
        )
        .first()
    )
    if existing is not None:
        return existing, stored

    link = DealAttachment(
        tenant_id=tenant_id,
        deal_id=deal.id,
        file_id=stored.id,
        created_by=uploaded_by,
    )
    db.add(link)
    db.commit()
    db.refresh(link)
    return link, stored


def list_attachments(db: Session, tenant_id: int, deal_id: int) -> List[Tuple[DealAttachment, StoredFile]]:
    """The files on this deal, newest first, with what the panel shows about each."""
    _deal(db, tenant_id, deal_id)
    rows = (
        db.query(DealAttachment, StoredFile)
        .join(StoredFile, StoredFile.id == DealAttachment.file_id)
        .filter(
            DealAttachment.tenant_id == tenant_id,
            DealAttachment.deal_id == deal_id,
        )
        .order_by(DealAttachment.created_at.desc(), DealAttachment.id.desc())
        .all()
    )
    return [(link, stored) for link, stored in rows]


def download(
    db: Session, tenant_id: int, deal_id: int, file_id: int
) -> Tuple[StoredFile, bytes]:
    """One file on this deal, scoped to the workspace and to the deal.

    The file id alone is not enough: a file that exists in the workspace but is
    attached to another deal is not this deal's to hand out.
    """
    _deal(db, tenant_id, deal_id)
    link = (
        db.query(DealAttachment)
        .filter(
            DealAttachment.tenant_id == tenant_id,
            DealAttachment.deal_id == deal_id,
            DealAttachment.file_id == file_id,
        )
        .first()
    )
    if link is None:
        raise Refusal(f"No file with id {file_id} on this deal.", status_code=404)
    return file_store.read(db, tenant_id, file_id)


def detach(db: Session, tenant_id: int, deal_id: int, file_id: int) -> None:
    """Remove the link. The file itself stays in the store, as receipts do."""
    _deal(db, tenant_id, deal_id)
    link = (
        db.query(DealAttachment)
        .filter(
            DealAttachment.tenant_id == tenant_id,
            DealAttachment.deal_id == deal_id,
            DealAttachment.file_id == file_id,
        )
        .first()
    )
    if link is None:
        raise Refusal(f"No file with id {file_id} on this deal.", status_code=404)
    db.delete(link)
    db.commit()
