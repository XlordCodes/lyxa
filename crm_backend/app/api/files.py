# app/api/files.py
"""
Module: Files API
Context: Documents

Upload and download for the documents a workspace carries. Both routes are
workspace-scoped, and the download is the only way a stored file is ever served:
the storage directory is not inside the web root.
"""

import logging

from fastapi import APIRouter, Depends, File, HTTPException, Response, UploadFile, status
from pydantic import BaseModel
from sqlalchemy.orm import Session

from app.core.permissions import require_member, require_viewer
from app.database import get_db
from app.models import User
from app.services import file_store
from app.services.file_store import FileRefused

logger = logging.getLogger(__name__)

router = APIRouter()


class FileOut(BaseModel):
    """What an upload answers with: enough to point a record at the file."""

    id: int
    filename: str
    mime_type: str
    byte_size: int


@router.post("/files", response_model=FileOut, status_code=status.HTTP_201_CREATED)
async def upload_file(
    file: UploadFile = File(...),
    current_user: User = Depends(require_member()),
    db: Session = Depends(get_db),
):
    """
    Store one document and return its id.

    The type is decided by the bytes, not by the name or the client's
    Content-Type, and the size is checked before anything is written.
    """
    content = await file.read(file_store.max_bytes() + 1)
    try:
        row = file_store.save(
            db,
            current_user.tenant_id,
            filename=file.filename or "document",
            content=content,
            uploaded_by=current_user.id,
        )
    except FileRefused as exc:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc))

    return {
        "id": row.id,
        "filename": row.filename,
        "mime_type": row.mime_type,
        "byte_size": row.byte_size,
    }


@router.get("/files/{file_id}")
def download_file(
    file_id: int,
    current_user: User = Depends(require_viewer()),
    db: Session = Depends(get_db),
):
    """
    Serve one stored document to the workspace that owns it.

    Always an attachment, always with the type we sniffed, and never sniffed
    again by the browser: that combination is what stops a stored file being
    rendered as a page in the app's own origin.
    """
    try:
        row, content = file_store.read(db, current_user.tenant_id, file_id)
    except FileRefused as exc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc))

    return Response(
        content=content,
        media_type=row.mime_type,
        headers={
            "Content-Disposition": f'attachment; filename="{row.filename}"',
            "X-Content-Type-Options": "nosniff",
            "Cache-Control": "private, no-store",
        },
    )
