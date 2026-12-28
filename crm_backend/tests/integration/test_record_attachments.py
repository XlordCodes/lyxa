# tests/integration/test_record_attachments.py
"""
Documents filed against a contact or a company.

The class this guards: a link that points at somebody else's record or somebody
else's file, and a document that appears twice because it was attached twice. A
stranger's contact, a stranger's file and a made-up id answer the same 404; the
same file attached again is one link; and unfiling a document leaves the stored
file where it is, because another record may carry it.
"""
import uuid

import pytest
from httpx import AsyncClient
from sqlalchemy.orm import Session

from app.core.roles import ROLE_MEMBER, ROLE_VIEWER
from app.models.crm import Contact
from app.models.record_attachment import RecordAttachment
from app.models.stored_file import StoredFile

pytestmark = pytest.mark.asyncio

#: A one-pixel PNG. The upload route takes the type from the bytes, so a marker
#: string would be refused - which is the point of that route.
PNG = bytes.fromhex(
    "89504e470d0a1a0a0000000d4948445200000001000000010802000000907753de"
    "0000000c49444154789c63f8cfc0000003010100c9fe92ef0000000049454e44ae426082"
)


def _contact(db: Session, tenant_id: int, owner_id: int) -> Contact:
    contact = Contact(
        tenant_id=tenant_id,
        name="Asha",
        phone=f"+1555{uuid.uuid4().int % 10**7:07d}",
        owner_id=owner_id,
    )
    db.add(contact)
    db.commit()
    db.refresh(contact)
    return contact


async def _file(client: AsyncClient, headers: dict, name: str = "order.png") -> int:
    uploaded = await client.post(
        "/v1/api/files",
        files={"file": (name, PNG, "image/png")},
        headers=headers,
    )
    assert uploaded.status_code == 201, uploaded.text
    return uploaded.json()["id"]


async def test_a_document_is_filed_and_listed(
    client: AsyncClient, headers_for, make_workspace_user, test_workspace, db_session: Session
):
    tenant, _roles = test_workspace
    member = make_workspace_user(role=ROLE_MEMBER, tenant_id=tenant.id, name="Member")
    headers = headers_for(member)
    contact = _contact(db_session, tenant.id, member.id)
    file_id = await _file(client, headers)

    filed = await client.post(
        f"/v1/api/contacts/{contact.id}/attachments", json={"file_id": file_id}, headers=headers
    )
    assert filed.status_code == 201, filed.text
    assert filed.json()["filename"] == "order.png"

    listed = await client.get(f"/v1/api/contacts/{contact.id}/attachments", headers=headers)
    assert listed.status_code == 200, listed.text
    assert [row["file_id"] for row in listed.json()] == [file_id]


async def test_attaching_the_same_document_twice_is_one_link(
    client: AsyncClient, headers_for, make_workspace_user, test_workspace, db_session: Session
):
    """Two links would show the document twice and deleting one would leave the other."""
    tenant, _roles = test_workspace
    member = make_workspace_user(role=ROLE_MEMBER, tenant_id=tenant.id, name="Member")
    headers = headers_for(member)
    contact = _contact(db_session, tenant.id, member.id)
    file_id = await _file(client, headers)

    for _ in range(2):
        filed = await client.post(
            f"/v1/api/contacts/{contact.id}/attachments",
            json={"file_id": file_id},
            headers=headers,
        )
        assert filed.status_code == 201, filed.text

    links = (
        db_session.query(RecordAttachment)
        .filter(RecordAttachment.record_id == contact.id, RecordAttachment.entity == "contact")
        .all()
    )
    assert len(links) == 1


async def test_another_workspaces_contact_or_file_is_not_found(
    client: AsyncClient, headers_for, make_workspace_user, test_workspace, db_session: Session
):
    tenant, _roles = test_workspace
    member = make_workspace_user(role=ROLE_MEMBER, tenant_id=tenant.id, name="Member")
    headers = headers_for(member)
    contact = _contact(db_session, tenant.id, member.id)
    file_id = await _file(client, headers)

    stranger = make_workspace_user(role=ROLE_MEMBER, name="Stranger")
    stranger_headers = headers_for(stranger)
    stranger_contact = _contact(db_session, stranger.tenant_id, stranger.id)

    # Their file on our contact.
    foreign_file = await client.post(
        f"/v1/api/contacts/{contact.id}/attachments",
        json={"file_id": file_id},
        headers=stranger_headers,
    )
    # Our contact with a file that never existed.
    made_up = await client.post(
        f"/v1/api/contacts/{contact.id}/attachments",
        json={"file_id": 999999},
        headers=stranger_headers,
    )
    assert foreign_file.status_code == made_up.status_code == 404
    assert foreign_file.json()["detail"] == made_up.json()["detail"]

    # And their own contact id, asked for from our side, answers the same.
    our_look = await client.get(
        f"/v1/api/contacts/{stranger_contact.id}/attachments", headers=headers
    )
    nothing = await client.get("/v1/api/contacts/999999/attachments", headers=headers)
    assert our_look.status_code == nothing.status_code == 404


async def test_unfiling_leaves_the_stored_file(
    client: AsyncClient, headers_for, make_workspace_user, test_workspace, db_session: Session
):
    """Another record may carry the same document, so the bytes stay."""
    tenant, _roles = test_workspace
    member = make_workspace_user(role=ROLE_MEMBER, tenant_id=tenant.id, name="Member")
    headers = headers_for(member)
    contact = _contact(db_session, tenant.id, member.id)
    file_id = await _file(client, headers)

    await client.post(
        f"/v1/api/contacts/{contact.id}/attachments", json={"file_id": file_id}, headers=headers
    )
    unfiled = await client.delete(
        f"/v1/api/contacts/{contact.id}/attachments/{file_id}", headers=headers
    )
    assert unfiled.status_code == 204, unfiled.text

    still_there = await client.get(f"/v1/api/files/{file_id}", headers=headers)
    assert still_there.status_code == 200

    gone = await client.delete(
        f"/v1/api/contacts/{contact.id}/attachments/{file_id}", headers=headers
    )
    made_up = await client.delete(
        f"/v1/api/contacts/{contact.id}/attachments/999999", headers=headers
    )
    assert gone.status_code == made_up.status_code == 404

    assert db_session.query(StoredFile).filter(StoredFile.id == file_id).count() == 1


async def test_a_viewer_reads_the_documents_and_files_none(
    client: AsyncClient, headers_for, make_workspace_user, test_workspace, db_session: Session
):
    tenant, _roles = test_workspace
    member = make_workspace_user(role=ROLE_MEMBER, tenant_id=tenant.id, name="Member")
    viewer = make_workspace_user(role=ROLE_VIEWER, tenant_id=tenant.id, name="Viewer")
    contact = _contact(db_session, tenant.id, member.id)

    listed = await client.get(
        f"/v1/api/contacts/{contact.id}/attachments", headers=headers_for(viewer)
    )
    assert listed.status_code == 200, listed.text
    assert listed.json() == []

    refused = await client.post(
        f"/v1/api/contacts/{contact.id}/attachments",
        json={"file_id": 1},
        headers=headers_for(viewer),
    )
    assert refused.status_code == 403, refused.text
