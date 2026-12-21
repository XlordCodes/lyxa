# tests/integration/test_inbound_media.py
"""
A file a customer sent, from the webhook to the thread and off the disk again.

The class of defect these guard: **the provider does not keep what a customer
sends, and this product used to act as if it did.** The webhook logged "handler
not yet implemented" and dropped the file; Meta's media id stops working after
seven days and its download URL after five minutes, so a message that arrived
with a photo was a message whose photo never existed. Every place that touches a
message had the same hole - the webhook did not accept it, nothing fetched it,
the thread had nothing to show, erasure did not know it was there, and retention
would have aged the message out and left the file on the volume.

Each test below names the instance it covers. The provider is a local stub
reached through ``WHATSAPP_GRAPH_BASE_URL``, which is the same setting the send
path uses, so the client is the real one.
"""

import hmac
import hashlib
import json
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import pytest
from httpx import AsyncClient
from sqlalchemy import text

from app.core.config import settings
from app.models.chat import ChatMessage, Conversation
from app.models.crm import Contact
from app.models.message_media import MessageMedia
from app.models.tenant import Tenant
from app.services import inbound_media
from app.services.erasure_service import ErasureService
from app.services.media_store import MediaStoreError, VolumeMediaStore
from app.tasks.retention_tasks import prune_workspace

pytestmark = pytest.mark.asyncio

APP_SECRET = "test_secret_inbound_media"

#: A one-pixel PNG. Real bytes, because the route serves what was stored.
PNG = bytes.fromhex(
    "89504e470d0a1a0a0000000d4948445200000001000000010802000000907753de"
    "0000000c49444154789c63f8cfc0000003010100c9fe92ef0000000049454e44ae426082"
)
#: A few bytes that stand in for a voice note. The store does not decode audio.
OGG = b"OggS\x00\x02" + b"\x00" * 64
PDF = b"%PDF-1.4\n%%EOF\n"


class GraphStub:
    """Meta's two endpoints for a file: the lookup, and the bytes."""

    def __init__(self):
        self.media = {}
        self.lookups = []
        self.downloads = []

    def add(self, media_id, *, content=PNG, mime_type="image/png", reported_size=None,
            lookup_status=200, download_status=200):
        self.media[media_id] = {
            "content": content,
            "mime_type": mime_type,
            "reported_size": len(content) if reported_size is None else reported_size,
            "lookup_status": lookup_status,
            "download_status": download_status,
        }


@pytest.fixture
def graph(monkeypatch):
    stub = GraphStub()

    class Handler(BaseHTTPRequestHandler):
        def do_GET(self):  # noqa: N802 - http.server's name
            parts = self.path.split("?")[0].strip("/").split("/")
            # /v17.0/<media id> -> the lookup; /download/<media id> -> the bytes
            if parts[0] == "download":
                media_id = parts[1]
                entry = stub.media.get(media_id)
                stub.downloads.append({"id": media_id, "auth": self.headers.get("Authorization")})
                if entry is None or entry["download_status"] != 200:
                    self.send_response(entry["download_status"] if entry else 404)
                    self.end_headers()
                    return
                body = entry["content"]
                self.send_response(200)
                self.send_header("Content-Type", entry["mime_type"])
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)
                return

            media_id = parts[-1]
            entry = stub.media.get(media_id)
            stub.lookups.append({"id": media_id, "auth": self.headers.get("Authorization")})
            if entry is None or entry["lookup_status"] != 200:
                status = entry["lookup_status"] if entry else 404
                body = json.dumps({"error": {"message": "Media not found", "code": 190}}).encode()
                self.send_response(status)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)
                return

            body = json.dumps(
                {
                    "id": media_id,
                    "url": f"http://127.0.0.1:{self.server.server_port}/download/{media_id}",
                    "mime_type": entry["mime_type"],
                    "file_size": entry["reported_size"],
                }
            ).encode()
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def log_message(self, *args):
            pass

    server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    monkeypatch.setattr(settings, "WHATSAPP_GRAPH_BASE_URL", f"http://127.0.0.1:{server.server_port}")
    try:
        yield stub
    finally:
        server.shutdown()
        server.server_close()


@pytest.fixture
def store(tmp_path, monkeypatch):
    """A media store of this test's own, so a file on disk can be looked for."""
    media_store = VolumeMediaStore(root=tmp_path / "media")
    monkeypatch.setattr(inbound_media, "media_store", media_store)
    return media_store


@pytest.fixture
def workspace(db_session):
    """A workspace with a number and a token, which is what a fetch needs."""
    tenant = Tenant(name="Inbound Media Workspace")
    tenant.wa_phone_number_id = "1234500001"
    tenant.wa_access_token = "test-token"
    db_session.add(tenant)
    db_session.commit()
    db_session.refresh(tenant)
    return tenant


def _webhook(tenant, *, kind, media_id, from_number="919999999999", wamid=None, caption=None,
             filename=None, mime_type=None, voice=None):
    content = {"id": media_id}
    if mime_type:
        content["mime_type"] = mime_type
    if caption:
        content["caption"] = caption
    if filename:
        content["filename"] = filename
    if voice is not None:
        content["voice"] = voice

    return {
        "object": "whatsapp_business_account",
        "entry": [
            {
                "id": "123456789",
                "changes": [
                    {
                        "value": {
                            "messaging_product": "whatsapp",
                            "metadata": {
                                "display_phone_number": tenant.wa_phone_number_id,
                                "phone_number_id": tenant.wa_phone_number_id,
                            },
                            "contacts": [{"profile": {"name": "Test"}, "wa_id": from_number}],
                            "messages": [
                                {
                                    "from": from_number,
                                    "id": wamid or f"wamid.{kind}.{media_id}",
                                    "timestamp": "1600000000",
                                    "type": kind,
                                    kind: content,
                                }
                            ],
                        },
                        "field": "messages",
                    }
                ],
            }
        ],
    }


async def _post(client, payload, monkeypatch, tenant=None):
    monkeypatch.setattr(settings, "WHATSAPP_APP_SECRET", APP_SECRET)
    raw = json.dumps(payload).encode("utf-8")
    signature = "sha256=" + hmac.new(APP_SECRET.encode(), raw, hashlib.sha256).hexdigest()
    return await client.post(
        "/v1/api/webhooks/whatsapp",
        content=raw,
        headers={"X-Hub-Signature-256": signature, "Content-Type": "application/json"},
    )


def _media_row(db_session, tenant, wamid):
    return (
        db_session.query(MessageMedia)
        .filter(MessageMedia.tenant_id == tenant.id, MessageMedia.wamid == wamid)
        .one()
    )


# ---------------------------------------------------------------------------
# The webhook accepts the file, and the worker keeps it
# ---------------------------------------------------------------------------


async def test_an_image_that_arrives_is_fetched_before_the_provider_forgets_it(
    client: AsyncClient, db_session, workspace, graph, store, monkeypatch, mock_celery_tasks
):
    """
    The whole path, once: a photo arrives, is queued, is fetched, is served.

    On the code this replaces, the webhook logged "handler not yet implemented"
    and there was no row and no file - so this test fails at its first assertion
    for the right reason: the workspace held nothing.
    """
    graph.add("media-image-1", content=PNG, mime_type="image/png")
    wamid = "wamid.image.media-image-1"

    response = await _post(
        client,
        _webhook(workspace, kind="image", media_id="media-image-1", caption="the delivery", mime_type="image/png"),
        monkeypatch,
    )
    assert response.status_code == 200, response.text

    message = db_session.query(ChatMessage).filter(ChatMessage.message_id == wamid).one()
    assert message.message_type == "image"
    assert message.text == "the delivery"

    row = _media_row(db_session, workspace, wamid)
    assert row.state == "pending"
    assert row.kind == "image"
    # The media id is queued, not the URL: the URL is dead in five minutes.
    mock_celery_tasks["media"].assert_called_once_with(workspace.id, row.id)

    stored = inbound_media.fetch_and_store(db_session, workspace.id, row.id)
    assert stored.state == "stored", stored.detail
    assert stored.byte_size == len(PNG)
    assert stored.mime_type == "image/png"
    assert store.read(stored.storage_key) == PNG
    # The token went with both calls: the URL is not public.
    assert graph.lookups[-1]["auth"] == "Bearer test-token"
    assert graph.downloads[-1]["auth"] == "Bearer test-token"


async def test_a_voice_note_is_stored_and_served_so_it_can_be_played(
    client: AsyncClient, db_session, workspace, graph, store, monkeypatch, make_workspace_user, headers_for
):
    user = make_workspace_user(tenant_id=workspace.id)
    graph.add("media-audio-1", content=OGG, mime_type="audio/ogg")

    response = await _post(
        client,
        _webhook(workspace, kind="audio", media_id="media-audio-1", mime_type="audio/ogg", voice=True),
        monkeypatch,
    )
    assert response.status_code == 200, response.text

    row = _media_row(db_session, workspace, "wamid.audio.media-audio-1")
    stored = inbound_media.fetch_and_store(db_session, workspace.id, row.id)
    assert stored.state == "stored", stored.detail

    served = await client.get(f"/v1/api/chat/media/{stored.id}", headers=headers_for(user))
    assert served.status_code == 200
    assert served.headers["content-type"].startswith("audio/ogg")
    assert served.content == OGG
    assert served.headers["x-content-type-options"] == "nosniff"


async def test_a_document_over_the_cap_is_recorded_and_not_kept(
    client: AsyncClient, db_session, workspace, graph, store, monkeypatch
):
    """Too large is a fact about the file, and the thread has to be able to say it."""
    graph.add("media-big-1", content=PDF, mime_type="application/pdf", reported_size=12 * 1024 * 1024)

    await _post(
        client,
        _webhook(
            workspace,
            kind="document",
            media_id="media-big-1",
            mime_type="application/pdf",
            filename="purchase-order.pdf",
        ),
        monkeypatch,
    )

    row = _media_row(db_session, workspace, "wamid.document.media-big-1")
    assert row.filename == "purchase-order.pdf"
    stored = inbound_media.fetch_and_store(db_session, workspace.id, row.id)

    assert stored.state == "too_large"
    assert stored.storage_key is None
    assert "12.0 MB" in stored.detail and "10 MB" in stored.detail
    # Nothing was downloaded on the way to refusing it.
    assert graph.downloads == []


async def test_a_download_that_fails_says_so_on_the_message(
    client: AsyncClient, db_session, workspace, graph, store, monkeypatch, make_workspace_user, headers_for
):
    user = make_workspace_user(tenant_id=workspace.id)
    graph.add("media-gone-1", content=PNG, mime_type="image/png", download_status=500)

    await _post(
        client,
        _webhook(workspace, kind="image", media_id="media-gone-1", mime_type="image/png"),
        monkeypatch,
    )
    row = _media_row(db_session, workspace, "wamid.image.media-gone-1")
    stored = inbound_media.fetch_and_store(db_session, workspace.id, row.id)
    assert stored.state == "failed"
    assert "could not be retrieved" in stored.detail

    # And the thread says it, on the message itself rather than only in a log.
    conversation = (
        db_session.query(Conversation)
        .filter(Conversation.tenant_id == workspace.id)
        .one()
    )
    thread = await client.get(
        f"/v1/api/chat/conversations/{conversation.id}", headers=headers_for(user)
    )
    assert thread.status_code == 200
    items = thread.json()["items"]
    assert items[0]["media"]["state"] == "failed"
    assert "could not be retrieved" in items[0]["media"]["detail"]

    # Nothing was stored, so nothing is served.
    assert (await client.get(f"/v1/api/chat/media/{stored.id}", headers=headers_for(user))).status_code == 404


async def test_a_redelivery_does_not_store_the_file_twice(
    client: AsyncClient, db_session, workspace, graph, store, monkeypatch
):
    """Meta retries a webhook it did not get a 200 for. One message, one file."""
    graph.add("media-image-2", content=PNG, mime_type="image/png")
    payload = _webhook(workspace, kind="image", media_id="media-image-2", mime_type="image/png")

    await _post(client, payload, monkeypatch)
    await _post(client, payload, monkeypatch)

    rows = (
        db_session.query(MessageMedia)
        .filter(MessageMedia.tenant_id == workspace.id)
        .all()
    )
    assert len(rows) == 1
    messages = db_session.query(ChatMessage).filter(ChatMessage.tenant_id == workspace.id).all()
    assert len(messages) == 1

    inbound_media.fetch_and_store(db_session, workspace.id, rows[0].id)
    inbound_media.fetch_and_store(db_session, workspace.id, rows[0].id)

    files = list((store.root / str(workspace.id)).glob("*"))
    assert len(files) == 1


async def test_another_workspace_cannot_download_the_file(
    client: AsyncClient, db_session, workspace, graph, store, monkeypatch, make_workspace_user, headers_for
):
    owner = make_workspace_user(tenant_id=workspace.id)
    stranger = make_workspace_user()

    graph.add("media-image-3", content=PNG, mime_type="image/png")
    await _post(
        client,
        _webhook(workspace, kind="image", media_id="media-image-3", mime_type="image/png"),
        monkeypatch,
    )
    row = _media_row(db_session, workspace, "wamid.image.media-image-3")
    stored = inbound_media.fetch_and_store(db_session, workspace.id, row.id)

    assert (await client.get(f"/v1/api/chat/media/{stored.id}", headers=headers_for(owner))).status_code == 200
    assert (await client.get(f"/v1/api/chat/media/{stored.id}", headers=headers_for(stranger))).status_code == 404


async def test_a_document_is_served_as_a_download_with_the_name_it_had(
    client: AsyncClient, db_session, workspace, graph, store, monkeypatch, make_workspace_user, headers_for
):
    user = make_workspace_user(tenant_id=workspace.id)
    graph.add("media-doc-1", content=PDF, mime_type="application/pdf")

    await _post(
        client,
        _webhook(
            workspace,
            kind="document",
            media_id="media-doc-1",
            mime_type="application/pdf",
            filename="purchase order.pdf",
        ),
        monkeypatch,
    )
    row = _media_row(db_session, workspace, "wamid.document.media-doc-1")
    stored = inbound_media.fetch_and_store(db_session, workspace.id, row.id)

    served = await client.get(f"/v1/api/chat/media/{stored.id}", headers=headers_for(user))
    assert served.status_code == 200
    # A PDF a stranger sent is never rendered in this app's origin.
    assert served.headers["content-type"] == "application/octet-stream"
    assert "attachment" in served.headers["content-disposition"]
    assert "purchase%20order.pdf" in served.headers["content-disposition"]


# ---------------------------------------------------------------------------
# Everywhere a message goes, its file goes too
# ---------------------------------------------------------------------------


async def test_erasing_a_customer_removes_the_file_from_the_volume(
    client: AsyncClient, db_session, workspace, graph, store, monkeypatch
):
    """
    Erasure counted messages and conversations and left the photo on disk.

    That is the instance of the class this covers: "erased" that leaves a voice
    note in a volume is not erasure, and the sentence the person is shown has to
    count the files so the count can be checked against something.
    """
    graph.add("media-image-4", content=PNG, mime_type="image/png")
    contact = Contact(tenant_id=workspace.id, name="Asha Rao", phone="+919999999999")
    db_session.add(contact)
    db_session.commit()
    db_session.refresh(contact)

    await _post(
        client,
        _webhook(workspace, kind="image", media_id="media-image-4", mime_type="image/png"),
        monkeypatch,
    )
    row = _media_row(db_session, workspace, "wamid.image.media-image-4")
    stored = inbound_media.fetch_and_store(db_session, workspace.id, row.id)
    assert stored.state == "stored"
    path = store.root / stored.storage_key
    assert path.exists()

    # A second message from the same customer whose file was never kept: the row
    # exists, the bytes do not. It must not add to the file count, or the
    # sentence says "2 files" about one photo.
    kept_nothing = ChatMessage(
        tenant_id=workspace.id,
        conversation_id=db_session.query(ChatMessage)
        .filter(ChatMessage.message_id == row.wamid)
        .one()
        .conversation_id,
        from_number="+919999999999",
        text="",
        message_id="wamid.image.4b",
        message_type="image",
    )
    db_session.add(kept_nothing)
    db_session.commit()
    db_session.refresh(kept_nothing)
    db_session.add(
        MessageMedia(
            tenant_id=workspace.id,
            message_id=kept_nothing.id,
            wamid="wamid.image.4b",
            kind="image",
            mime_type="image/png",
            state="too_large",
            detail="The customer sent a file of 24.0 MB, which is larger than the 10 MB this workspace keeps.",
        )
    )
    db_session.commit()

    result = ErasureService(db_session).erase_customer(workspace.id, contact.id)

    assert result.files == 1, "the count is files on the volume, not rows"
    assert result.messages == 2
    assert not path.exists()
    assert (
        db_session.query(MessageMedia).filter(MessageMedia.tenant_id == workspace.id).count() == 0
    )


async def test_retention_removes_the_files_it_ages_out(
    client: AsyncClient, db_session, workspace, graph, store, monkeypatch
):
    """
    The retention window deleted the message and would have kept the photo.

    Same class, different door: a file whose message is gone is a file the
    workspace no longer has any reason to hold.
    """
    from datetime import datetime, timedelta, timezone

    graph.add("media-image-5", content=PNG, mime_type="image/png")
    await _post(
        client,
        _webhook(workspace, kind="image", media_id="media-image-5", mime_type="image/png"),
        monkeypatch,
    )
    row = _media_row(db_session, workspace, "wamid.image.media-image-5")
    stored = inbound_media.fetch_and_store(db_session, workspace.id, row.id)
    path = store.root / stored.storage_key
    assert path.exists()

    # The message is older than the window the workspace keeps.
    message = db_session.query(ChatMessage).filter(ChatMessage.message_id == row.wamid).one()
    message.created_at = datetime.now(timezone.utc) - timedelta(days=400)
    workspace.message_retention_days = 90
    db_session.commit()

    removed = prune_workspace(db_session, workspace)

    assert removed["messages"] == 1
    assert removed["files"] == 1
    assert not path.exists()


# ---------------------------------------------------------------------------
# The number, which is how a file arrives
# ---------------------------------------------------------------------------


async def test_a_file_still_belongs_to_the_customer_after_their_number_is_canonicalised(
    client: AsyncClient, db_session, workspace, graph, store, monkeypatch, make_workspace_user, headers_for
):
    """
    Media arrives by number, and the stored form of a number has changed once.

    Migration 0067 rewrote every conversation's ``customer_number`` to one
    canonical spelling. A file attached by number would have been orphaned by
    that; this row is attached to the message, so the rewrite cannot touch it.
    The test does what that migration did - rewrites the number on the rows - and
    then asks for the file again.
    """
    user = make_workspace_user(tenant_id=workspace.id)
    graph.add("media-image-6", content=PNG, mime_type="image/png")

    await _post(
        client,
        _webhook(workspace, kind="image", media_id="media-image-6", from_number="919999999999",
                 mime_type="image/png", wamid="wamid.image.6"),
        monkeypatch,
    )
    row = _media_row(db_session, workspace, "wamid.image.6")
    stored = inbound_media.fetch_and_store(db_session, workspace.id, row.id)
    assert stored.state == "stored"

    conversation = (
        db_session.query(Conversation).filter(Conversation.tenant_id == workspace.id).one()
    )
    original_number = conversation.customer_number

    # What the canonicalisation migration did to the rows: the number rewritten
    # to the one spelling the product now uses everywhere.
    conversation.customer_number = "+91" + original_number.lstrip("+").lstrip("91")
    db_session.commit()

    # The file is where it was, and the thread still finds it on its message.
    assert (store.root / stored.storage_key).exists()
    again = (
        db_session.query(MessageMedia)
        .filter(MessageMedia.id == stored.id, MessageMedia.message_id == stored.message_id)
        .one()
    )
    assert again.state == "stored"

    thread = await client.get(
        f"/v1/api/chat/conversations/{conversation.id}", headers=headers_for(user)
    )
    assert thread.status_code == 200
    items = thread.json()["items"]
    assert items[0]["media"]["state"] == "stored"
    assert (
        await client.get(f"/v1/api/chat/media/{stored.id}", headers=headers_for(user))
    ).status_code == 200


async def test_the_webhook_stores_nothing_when_the_file_has_no_id(
    client: AsyncClient, db_session, workspace, graph, store, monkeypatch
):
    """A malformed payload is not a file. It is also not a crash."""
    payload = _webhook(workspace, kind="image", media_id="x")
    del payload["entry"][0]["changes"][0]["value"]["messages"][0]["image"]["id"]

    response = await _post(client, payload, monkeypatch)

    # The schema refuses the payload, and the answer is still 200 so Meta does
    # not retry a body it will never accept.
    assert response.status_code == 200
    assert db_session.query(MessageMedia).filter(MessageMedia.tenant_id == workspace.id).count() == 0


async def test_the_table_exists_so_a_file_has_somewhere_to_be_recorded(db_session):
    """The migration, asserted rather than assumed: no table, no feature."""
    assert db_session.execute(text("SELECT count(*) FROM message_media")).scalar() == 0


# ---------------------------------------------------------------------------
# A delete that deletes the file, and an id that stays deleted
# ---------------------------------------------------------------------------


async def test_deleting_a_message_takes_its_file_off_the_volume(
    client: AsyncClient, db_session, workspace, graph, store, monkeypatch, make_workspace_user, headers_for
):
    """
    The class: a delete that deletes less than it says.

    Deleting the message removed the row, the media row cascaded, the route 404'd
    - and the customer's photo stayed on the volume, unreachable by anything and
    never cleaned. Deleting a message has to delete what it carried.
    """
    user = make_workspace_user(tenant_id=workspace.id)
    graph.add("media-del-1", content=PNG, mime_type="image/png")

    await _post(
        client,
        _webhook(workspace, kind="image", media_id="media-del-1", mime_type="image/png", wamid="wamid.del.1"),
        monkeypatch,
    )
    row = _media_row(db_session, workspace, "wamid.del.1")
    stored = inbound_media.fetch_and_store(db_session, workspace.id, row.id)
    path = store.root / stored.storage_key
    assert path.exists()

    deleted = await client.delete(f"/v1/api/messages/{stored.message_id}", headers=headers_for(user))
    assert deleted.status_code == 200, deleted.text

    assert not path.exists(), "the file outlived the message that carried it"
    assert db_session.query(MessageMedia).filter(MessageMedia.tenant_id == workspace.id).count() == 0
    assert db_session.execute(
        text("SELECT count(*) FROM message_tombstones WHERE tenant_id = :t AND wamid = 'wamid.del.1'"),
        {"t": workspace.id},
    ).scalar() == 1


async def test_a_redelivered_message_stays_deleted(
    client: AsyncClient, db_session, workspace, graph, store, monkeypatch, make_workspace_user, headers_for
):
    """
    The other half of the same class: dedupe that only held while a row survived.

    After a delete the row was gone, so a redelivery stored the message again and
    fetched a SECOND copy of the file. The tombstone is what the dedupe holds on
    to once the row is gone.
    """
    user = make_workspace_user(tenant_id=workspace.id)
    graph.add("media-redel-1", content=PNG, mime_type="image/png")
    payload = _webhook(
        workspace, kind="image", media_id="media-redel-1", mime_type="image/png", wamid="wamid.redel.1"
    )

    await _post(client, payload, monkeypatch)
    row = _media_row(db_session, workspace, "wamid.redel.1")
    stored = inbound_media.fetch_and_store(db_session, workspace.id, row.id)
    await client.delete(f"/v1/api/messages/{stored.message_id}", headers=headers_for(user))

    assert sorted(p.name for p in (store.root / str(workspace.id)).glob("*")) == []

    # The provider redelivers the message it never got a 200 for.
    again = await _post(client, payload, monkeypatch)
    assert again.status_code == 200
    assert db_session.query(ChatMessage).filter(ChatMessage.message_id == "wamid.redel.1").count() == 0
    assert db_session.query(MessageMedia).filter(MessageMedia.tenant_id == workspace.id).count() == 0
    assert sorted(p.name for p in (store.root / str(workspace.id)).glob("*")) == []


async def test_a_redelivery_after_an_erasure_does_not_bring_the_customer_back(
    client: AsyncClient, db_session, workspace, graph, store, monkeypatch
):
    """An erasure is a promise to a person. A provider retry must not undo it."""
    graph.add("media-erase-1", content=PNG, mime_type="image/png")
    contact = Contact(tenant_id=workspace.id, name="Asha Rao", phone="+919999999999")
    db_session.add(contact)
    db_session.commit()
    db_session.refresh(contact)

    payload = _webhook(
        workspace, kind="image", media_id="media-erase-1", mime_type="image/png", wamid="wamid.erase.1"
    )
    await _post(client, payload, monkeypatch)
    row = _media_row(db_session, workspace, "wamid.erase.1")
    inbound_media.fetch_and_store(db_session, workspace.id, row.id)

    ErasureService(db_session).erase_customer(workspace.id, contact.id)

    again = await _post(client, payload, monkeypatch)
    assert again.status_code == 200
    assert db_session.query(ChatMessage).filter(ChatMessage.message_id == "wamid.erase.1").count() == 0
    assert db_session.query(MessageMedia).filter(MessageMedia.tenant_id == workspace.id).count() == 0


# ---------------------------------------------------------------------------
# The bytes decide what the file is
# ---------------------------------------------------------------------------


async def test_a_file_that_is_not_what_it_claimed_is_stored_as_what_it_is(
    client: AsyncClient, db_session, workspace, graph, store, monkeypatch, make_workspace_user, headers_for
):
    """
    The class: trusting a claim over the thing itself.

    A file declaring image/png whose bytes are HTML was served inline as
    image/png, which is a broken frame in the thread with no explanation. The
    bytes decide the type now, and the row carries the sentence that explains it.
    """
    user = make_workspace_user(tenant_id=workspace.id)
    graph.add("media-lie-1", content=b"<html><body>not a picture</body></html>", mime_type="image/png")

    await _post(
        client,
        _webhook(workspace, kind="image", media_id="media-lie-1", mime_type="image/png", wamid="wamid.lie.1"),
        monkeypatch,
    )
    row = _media_row(db_session, workspace, "wamid.lie.1")
    stored = inbound_media.fetch_and_store(db_session, workspace.id, row.id)

    assert stored.state == "stored"
    assert stored.mime_type == "application/octet-stream"
    assert "not a type this product can show" in (stored.detail or "")

    served = await client.get(f"/v1/api/chat/media/{stored.id}", headers=headers_for(user))
    assert served.status_code == 200
    assert served.headers["content-type"] == "application/octet-stream"
    assert "attachment" in served.headers["content-disposition"]

    conversation = db_session.query(Conversation).filter(Conversation.tenant_id == workspace.id).one()
    thread = await client.get(
        f"/v1/api/chat/conversations/{conversation.id}", headers=headers_for(user)
    )
    media = thread.json()["items"][0]["media"]
    assert media["mime_type"] == "application/octet-stream"
    assert "not a type this product can show" in media["detail"]


async def test_a_png_that_is_a_png_keeps_its_type_and_its_sentence_empty(
    client: AsyncClient, db_session, workspace, graph, store, monkeypatch
):
    """The other side of the same check: a real picture is not second-guessed."""
    graph.add("media-png-1", content=PNG, mime_type="image/png")
    await _post(
        client,
        _webhook(workspace, kind="image", media_id="media-png-1", mime_type="image/png", wamid="wamid.png.1"),
        monkeypatch,
    )
    row = _media_row(db_session, workspace, "wamid.png.1")
    stored = inbound_media.fetch_and_store(db_session, workspace.id, row.id)

    assert stored.mime_type == "image/png"
    assert stored.detail is None


async def test_a_voice_note_declared_as_audio_ogg_is_recognised_as_ogg(
    client: AsyncClient, db_session, workspace, graph, store, monkeypatch
):
    """A voice note is Ogg, and Ogg is what the bytes say: no false disagreement."""
    graph.add("media-ogg-1", content=OGG, mime_type="audio/ogg")
    await _post(
        client,
        _webhook(workspace, kind="audio", media_id="media-ogg-1", mime_type="audio/ogg", wamid="wamid.ogg.1"),
        monkeypatch,
    )
    row = _media_row(db_session, workspace, "wamid.ogg.1")
    stored = inbound_media.fetch_and_store(db_session, workspace.id, row.id)

    assert stored.mime_type == "audio/ogg"
    assert stored.detail is None


# ---------------------------------------------------------------------------
# A file that could not be fetched can be asked for again
# ---------------------------------------------------------------------------


async def test_a_failed_file_can_be_asked_for_again(
    client: AsyncClient, db_session, workspace, graph, store, monkeypatch, make_workspace_user, headers_for, mock_celery_tasks
):
    """
    The class: a sentence that says more than the product knows.

    "The file could not be retrieved" read as "it is gone", and the bubble offered
    nothing - but a media id stays fetchable for seven days, so a download that
    failed on a bad minute is retryable for most of a week. Try again re-queues
    the fetch and the same row goes back through pending to stored.
    """
    user = make_workspace_user(tenant_id=workspace.id)
    graph.add("media-retry-1", content=PNG, mime_type="image/png", download_status=500)

    await _post(
        client,
        _webhook(workspace, kind="image", media_id="media-retry-1", mime_type="image/png", wamid="wamid.retry.1"),
        monkeypatch,
    )
    row = _media_row(db_session, workspace, "wamid.retry.1")
    stored = inbound_media.fetch_and_store(db_session, workspace.id, row.id)
    assert stored.state == "failed"
    assert stored.detail

    mock_celery_tasks["media"].reset_mock()

    # The provider is healthy again when the retry runs.
    graph.media["media-retry-1"]["download_status"] = 200

    retried = await client.post(f"/v1/api/chat/media/{row.id}/retry", headers=headers_for(user))
    assert retried.status_code == 202, retried.text
    body = retried.json()
    assert body["state"] == "pending"
    assert body["detail"] is None
    mock_celery_tasks["media"].assert_called_once_with(workspace.id, row.id)

    db_session.expire_all()
    again = inbound_media.fetch_and_store(db_session, workspace.id, row.id)
    assert again.state == "stored", again.detail
    assert again.byte_size == len(PNG)


async def test_a_queue_that_is_down_says_so_and_leaves_the_row_failed(
    client: AsyncClient, db_session, workspace, graph, store, monkeypatch, make_workspace_user, headers_for, mock_celery_tasks
):
    """
    The class: a route that reports success for work nothing will do.

    With the broker down this route answered 202 with a success body and left the
    row pending, and the only record was a log line - which is the exact lie its
    own docstring said it avoided. A pending row nothing will ever pick up is
    worse than a failed one, because it looks like progress and takes the button
    away.
    """
    user = make_workspace_user(tenant_id=workspace.id)
    graph.add("media-retry-4", content=PNG, mime_type="image/png", download_status=500)
    await _post(
        client,
        _webhook(workspace, kind="image", media_id="media-retry-4", mime_type="image/png", wamid="wamid.retry.4"),
        monkeypatch,
    )
    row = _media_row(db_session, workspace, "wamid.retry.4")
    inbound_media.fetch_and_store(db_session, workspace.id, row.id)

    mock_celery_tasks["media"].side_effect = RuntimeError("Error 111 connecting to 127.0.0.1:6379")

    refused = await client.post(f"/v1/api/chat/media/{row.id}/retry", headers=headers_for(user))

    assert refused.status_code == 503, refused.text
    # Which of the two sentences depends on whether there is a queue to reach at
    # all: "try again in a moment" is false when nothing is running.
    assert "not running" in refused.json()["detail"] or "no queue set up" in refused.json()["detail"], refused.text

    db_session.expire_all()
    after = db_session.query(type(row)).filter(type(row).id == row.id).one()
    assert after.state == "failed", "a pending row nothing will pick up reads as progress"
    assert "not running" in (after.detail or "") or "no queue set up" in (after.detail or "")

    # And the button is still worth pressing: with the queue back, the same row
    # goes through pending to stored.
    mock_celery_tasks["media"].side_effect = None
    graph.media["media-retry-4"]["download_status"] = 200
    again = await client.post(f"/v1/api/chat/media/{row.id}/retry", headers=headers_for(user))
    assert again.status_code == 202, again.text
    assert again.json()["state"] == "pending"


async def test_the_state_route_answers_one_rows_state_and_nothing_else(
    client: AsyncClient, db_session, workspace, graph, store, monkeypatch, make_workspace_user, headers_for
):
    """
    The thread polls this while a fetch is in flight, so it answers one row's
    state rather than the message list - and another workspace's id answers
    exactly what an id that never existed answers.
    """
    user = make_workspace_user(tenant_id=workspace.id)
    graph.add("media-state-1", content=PNG, mime_type="image/png", download_status=500)
    await _post(
        client,
        _webhook(workspace, kind="image", media_id="media-state-1", mime_type="image/png", wamid="wamid.state.1"),
        monkeypatch,
    )
    row = _media_row(db_session, workspace, "wamid.state.1")
    inbound_media.fetch_and_store(db_session, workspace.id, row.id)

    answered = await client.get(f"/v1/api/chat/media/{row.id}/state", headers=headers_for(user))

    assert answered.status_code == 200, answered.text
    body = answered.json()
    assert body["id"] == row.id
    assert body["state"] == "failed"
    assert body["detail"]
    # Nothing of the message, the customer or the file's bytes: one row's state.
    assert set(body) == {"id", "state", "detail"}

    # A stranger's token on this id is the same answer as an id that never was.
    stranger = make_workspace_user()
    stranger_answer = await client.get(
        f"/v1/api/chat/media/{row.id}/state", headers=headers_for(stranger)
    )
    missing = await client.get("/v1/api/chat/media/99999999/state", headers=headers_for(stranger))
    assert stranger_answer.status_code == missing.status_code == 404
    # The same words, not the same body: each answer carries its own request id.
    assert stranger_answer.json()["detail"] == missing.json()["detail"]
    assert stranger_answer.json()["error"]["code"] == missing.json()["error"]["code"]


async def test_trying_again_on_a_file_that_is_here_says_so(
    client: AsyncClient, db_session, workspace, graph, store, monkeypatch, make_workspace_user, headers_for
):
    """A refusal that names what the row is instead of a 404 that reads as gone."""
    user = make_workspace_user(tenant_id=workspace.id)
    graph.add("media-retry-2", content=PNG, mime_type="image/png")
    await _post(
        client,
        _webhook(workspace, kind="image", media_id="media-retry-2", mime_type="image/png", wamid="wamid.retry.2"),
        monkeypatch,
    )
    row = _media_row(db_session, workspace, "wamid.retry.2")
    inbound_media.fetch_and_store(db_session, workspace.id, row.id)

    refused = await client.post(f"/v1/api/chat/media/{row.id}/retry", headers=headers_for(user))
    assert refused.status_code == 409
    assert "already here" in refused.json()["detail"]


async def test_another_workspace_cannot_retry_this_file(
    client: AsyncClient, db_session, workspace, graph, store, monkeypatch, make_workspace_user, headers_for
):
    owner = make_workspace_user(tenant_id=workspace.id)
    stranger = make_workspace_user()
    graph.add("media-retry-3", content=PNG, mime_type="image/png", download_status=500)
    await _post(
        client,
        _webhook(workspace, kind="image", media_id="media-retry-3", mime_type="image/png", wamid="wamid.retry.3"),
        monkeypatch,
    )
    row = _media_row(db_session, workspace, "wamid.retry.3")
    inbound_media.fetch_and_store(db_session, workspace.id, row.id)

    assert (await client.post(f"/v1/api/chat/media/{row.id}/retry", headers=headers_for(stranger))).status_code == 404
    assert (await client.post(f"/v1/api/chat/media/{row.id}/retry", headers=headers_for(owner))).status_code == 202


# ---------------------------------------------------------------------------
# The queue path, with a real broker and a real worker
# ---------------------------------------------------------------------------
#
# Every other proof in this file calls fetch_and_store directly, so webhook ->
# delay -> worker had never run as a queue. It cannot run on a laptop here: the
# Redis stand-in has no Lua, and Kombu's transport needs it for its visibility
# timeout, so the worker dies on start with "unknown command 'EVALSHA'". CI runs a
# real Redis service (see .github/workflows/ci.yml), so these two run there and
# skip here rather than passing on a stand-in that proves nothing.


def _broker_has_lua() -> bool:
    """Whether the configured broker is a real Redis that can run Lua scripts."""
    import redis as redis_lib

    from app.core.config import settings

    try:
        client = redis_lib.Redis(
            host=settings.REDIS_HOST,
            port=settings.REDIS_PORT,
            db=settings.REDIS_DB,
            socket_connect_timeout=1,
        )
        client.execute_command("SCRIPT", "LOAD", "return 1")
        return True
    except Exception:
        return False


class WorkerLog:
    """
    What a worker did, in words, so a failure names the half that broke.

    A test that waits for a row to change cannot tell three faults apart: the
    publish never left, nothing was consuming the queue, or the task ran and
    failed. All three look like a row that stayed pending - which is how this
    test failed twice without naming anything.
    """

    def __init__(self):
        self.events = []

    def __enter__(self):
        from celery import signals

        self._signals = signals
        signals.task_success.connect(self._succeeded)
        signals.task_failure.connect(self._failed)
        signals.task_retry.connect(self._retried)
        return self

    def __exit__(self, *exc_info):
        signals = self._signals
        signals.task_success.disconnect(self._succeeded)
        signals.task_failure.disconnect(self._failed)
        signals.task_retry.disconnect(self._retried)
        return False

    def _succeeded(self, sender=None, result=None, **kwargs):
        self.events.append(f"{sender} finished and returned {result!r}")

    def _failed(self, sender=None, exception=None, traceback=None, **kwargs):
        last = (traceback or "").strip().splitlines()[-1:] or [""]
        self.events.append(f"{sender} raised {exception!r} ({last[0].strip()})")

    def _retried(self, sender=None, reason=None, **kwargs):
        self.events.append(f"{sender} asked to be retried: {reason!r}")

    def say(self) -> str:
        return "; ".join(self.events) if self.events else "the worker ran no task at all"


def _a_publish_the_worker_will_receive(task, published: dict):
    """
    Put the real publish back, in the shape the caller uses.

    ``delay()`` takes the task's own arguments positionally and ``apply_async()``
    takes ``args=`` and ``kwargs=``, so pointing one at the other publishes
    nothing at all - which is what this suite did, silently, until the handler's
    own log line named it.
    """

    def _delay_like_the_caller(*args, **kwargs):
        result = task.apply_async(args=args, kwargs=kwargs)
        published["id"] = getattr(result, "id", None)
        return result

    return _delay_like_the_caller


needs_a_real_broker = pytest.mark.skipif(
    not _broker_has_lua(),
    reason=(
        "the configured broker cannot run Lua, so a Celery worker cannot start on it; "
        "this runs in CI, where a real Redis is a service"
    ),
)


async def _wait_for_state(db_session, row_id, wanted, seconds=20.0):
    import asyncio

    from app.models.message_media import MessageMedia

    deadline = asyncio.get_event_loop().time() + seconds
    while asyncio.get_event_loop().time() < deadline:
        db_session.expire_all()
        row = db_session.query(MessageMedia).filter(MessageMedia.id == row_id).first()
        if row is not None and row.state == wanted:
            return row
        await asyncio.sleep(0.2)
    db_session.expire_all()
    return db_session.query(MessageMedia).filter(MessageMedia.id == row_id).first()


@pytest.fixture
def committed_workspace(committing_client):
    """
    A workspace a worker can see, because it is really committed.

    Every other test here shares one transaction with the app under test, which
    is what makes the suite fast and isolated - and what makes a worker, on its
    own connection, unable to see a single row of it. A worker that cannot see
    its row returns "Not Found" and looks exactly like a worker that never ran.
    """
    import uuid

    _, session = committing_client
    tenant = Tenant(name="Inbound Media Worker Workspace")
    tenant.wa_phone_number_id = f"PNID{uuid.uuid4().hex[:10]}"
    tenant.wa_access_token = "test-token"
    session.add(tenant)
    session.commit()
    session.refresh(tenant)
    return tenant


async def _wait_for_state_committed(fresh_session, row_id, wanted, seconds=25.0):
    """Poll through a new connection each time: only committed state is visible."""
    import asyncio

    deadline = asyncio.get_event_loop().time() + seconds
    row = None
    while asyncio.get_event_loop().time() < deadline:
        session = fresh_session()
        try:
            row = session.query(MessageMedia).filter(MessageMedia.id == row_id).first()
        finally:
            session.close()
        if row is not None and row.state == wanted:
            return row
        await asyncio.sleep(0.25)
    return row


@needs_a_real_broker
async def test_a_webhook_reaches_a_worker_and_the_file_is_stored(
    committing_client, fresh_session, committed_workspace, graph, store, monkeypatch
):
    """
    The production path, once: the request queues it and a worker does it.

    Every write here is committed on a real connection and read back through
    another one, because a worker opens its own connection and can only see what
    was actually committed. Handing the worker the test's session instead is what
    broke this test twice: two threads sharing one Session, and SQLAlchemy
    refused the second one outright.
    """
    from celery.contrib.testing.worker import start_worker

    from app.core.celery_app import celery_app
    from app.tasks.whatsapp_tasks import fetch_inbound_media

    client, _ = committing_client
    published: dict = {}
    monkeypatch.setattr(
        fetch_inbound_media, "delay", _a_publish_the_worker_will_receive(fetch_inbound_media, published)
    )
    graph.add("media-queue-1", content=PNG, mime_type="image/png")

    with WorkerLog() as log:
        with start_worker(celery_app, pool="solo", perform_ping_check=False, loglevel="info"):
            assert celery_app.control.ping(timeout=2.0), (
                "no worker answered the broker, so nothing was consuming the queue"
            )

            response = await _post(
                client,
                _webhook(
                    committed_workspace,
                    kind="image",
                    media_id="media-queue-1",
                    mime_type="image/png",
                    wamid="wamid.queue.1",
                ),
                monkeypatch,
            )
            assert response.status_code == 200, response.text
            assert published.get("id"), (
                "the webhook answered 200 but queued nothing: the publish never reached the broker"
            )

            session = fresh_session()
            try:
                row_id = (
                    session.query(MessageMedia)
                    .filter(
                        MessageMedia.tenant_id == committed_workspace.id,
                        MessageMedia.wamid == "wamid.queue.1",
                    )
                    .one()
                    .id
                )
            finally:
                session.close()

            done = await _wait_for_state_committed(fresh_session, row_id, "stored")

    assert done is not None and done.state == "stored", (
        f"the task said: {log.say()}; the row says: {getattr(done, 'detail', None)!r}"
    )
    assert store.read(done.storage_key) == PNG


@needs_a_real_broker
async def test_a_task_whose_message_was_deleted_stores_nothing_and_does_not_retry(
    committing_client, fresh_session, committed_workspace, graph, store, monkeypatch
):
    """
    The tombstone's other half, inside the task rather than the handler.

    A fetch queued before somebody deleted the message must not resurrect it, and
    must not fail and be retried for ever: it finds no row, says so, and the task
    completes. The delete route itself is proved elsewhere; what is under test
    here is what the task does when the row is gone.
    """
    from celery.contrib.testing.worker import start_worker

    from app.core.celery_app import celery_app
    from app.tasks.whatsapp_tasks import fetch_inbound_media

    client, _ = committing_client
    published: dict = {}
    monkeypatch.setattr(
        fetch_inbound_media, "delay", _a_publish_the_worker_will_receive(fetch_inbound_media, published)
    )
    graph.add("media-queue-2", content=PNG, mime_type="image/png")

    # Queued, and nothing is consuming the queue yet.
    await _post(
        client,
        _webhook(
            committed_workspace,
            kind="image",
            media_id="media-queue-2",
            mime_type="image/png",
            wamid="wamid.queue.2",
        ),
        monkeypatch,
    )
    assert published.get("id"), "the webhook queued nothing, so this test would prove nothing"

    session = fresh_session()
    try:
        row = (
            session.query(MessageMedia)
            .filter(
                MessageMedia.tenant_id == committed_workspace.id,
                MessageMedia.wamid == "wamid.queue.2",
            )
            .one()
        )
        session.query(MessageMedia).filter(MessageMedia.id == row.id).delete()
        session.commit()
    finally:
        session.close()

    # Now the worker starts and finds the task waiting for a message that is gone.
    with WorkerLog() as log:
        with start_worker(celery_app, pool="solo", perform_ping_check=False, loglevel="info"):
            import asyncio

            await asyncio.sleep(4.0)

    assert log.events, "the worker never picked the task up, so nothing was proved"
    assert not any("asked to be retried" in line for line in log.events), log.say()
    assert "Not Found" in log.say(), f"the task did not say it found nothing: {log.say()}"

    session = fresh_session()
    try:
        assert (
            session.query(MessageMedia)
            .filter(MessageMedia.tenant_id == committed_workspace.id)
            .count()
            == 0
        )
    finally:
        session.close()
    assert sorted(p.name for p in (store.root / str(committed_workspace.id)).glob("*")) == []


# ---------------------------------------------------------------------------
# A number that cannot receive a message says so before somebody types one
# ---------------------------------------------------------------------------


async def test_a_refused_send_records_that_the_number_is_not_on_whatsapp(
    client: AsyncClient, db_session, workspace, monkeypatch, make_workspace_user, headers_for
):
    """
    The class: a fact learned once and thrown away with the response.

    Meta's 131026 means the recipient has no WhatsApp account. The send route has
    said so since #362, but only in that one answer - the next person opened the
    same thread and typed into the same void. It is written on the customer now.
    """
    from app.integrations.whatsapp_client import WhatsAppAPIError
    from app.models.crm import Contact
    from app.services import whatsapp_gate
    from app.services.consent_service import ConsentService

    user = make_workspace_user(tenant_id=workspace.id)
    contact = Contact(tenant_id=workspace.id, name="No WhatsApp", phone="+919888777666")
    db_session.add(contact)
    db_session.commit()
    db_session.refresh(contact)
    # A message from the number, so the 24-hour window is open and the send
    # reaches the provider - and so the record starts out saying the number is on
    # WhatsApp, which makes the flip to "not on" the thing being proven.
    await _post(
        client,
        _text_webhook(workspace, "919888777666", "wamid.wa.not.1"),
        monkeypatch,
    )
    db_session.expire_all()
    assert db_session.query(Contact).filter(Contact.id == contact.id).one().whatsapp_state == "on"

    class Refusing:
        async def send_text_message(self, *args, **kwargs):
            raise WhatsAppAPIError("(#131026) Message undeliverable", code=131026, status_code=400)

    monkeypatch.setattr("app.api.whatsapp.whatsapp_client", Refusing())

    response = await client.post(
        "/v1/api/whatsapp/send-text",
        json={"to_number": "+919888777666", "message": "hello"},
        headers=headers_for(user),
    )
    assert response.status_code == 400
    assert "not on WhatsApp" in response.json()["detail"]

    db_session.expire_all()
    again = db_session.query(Contact).filter(Contact.id == contact.id).one()
    assert again.whatsapp_state == whatsapp_gate.WHATSAPP_NOT_ON
    assert again.whatsapp_checked_at is not None


async def test_an_inbound_message_records_that_the_number_is_on_whatsapp(
    client: AsyncClient, db_session, workspace, monkeypatch, make_workspace_user
):
    """And the fact goes back to 'on' when the number writes in, so a fixed number clears."""
    from app.models.crm import Contact
    from app.services import whatsapp_gate

    contact = Contact(tenant_id=workspace.id, name="On WhatsApp", phone="+919777666555")
    db_session.add(contact)
    db_session.commit()
    db_session.refresh(contact)

    await _post(
        client,
        _webhook(workspace, kind="text", media_id=None, from_number="919777666555") if False else _text_webhook(workspace, "919777666555", "wamid.wa.on.1"),
        monkeypatch,
    )

    db_session.expire_all()
    again = db_session.query(Contact).filter(Contact.id == contact.id).one()
    assert again.whatsapp_state == whatsapp_gate.WHATSAPP_ON


def _text_webhook(tenant, from_number, wamid, body="hello"):
    return {
        "object": "whatsapp_business_account",
        "entry": [{"id": "1", "changes": [{"field": "messages", "value": {
            "messaging_product": "whatsapp",
            "metadata": {"display_phone_number": tenant.wa_phone_number_id,
                         "phone_number_id": tenant.wa_phone_number_id},
            "contacts": [{"profile": {"name": "T"}, "wa_id": from_number}],
            "messages": [{"from": from_number, "id": wamid, "timestamp": "1600000000",
                          "type": "text", "text": {"body": body}}],
        }}]}],
    }

async def test_erasing_a_customer_removes_the_bytes_and_not_only_the_rows(
    client: AsyncClient, db_session, workspace, graph, store, monkeypatch
):
    """
    The class: a count about rows being read as a promise about files.

    The erasure answers with a number of files removed, and the sentence it
    builds that number from says the files were actually on the volume and are
    now gone. Every test around it checked rows - the media row, the message row
    - and a row is not a file. A delete that forgot the volume would have left
    the customer's photo on disk while the workspace told them everything about
    them was erased, and every one of those tests would still have passed.

    So this reads the file back before the erasure and expects the store to
    refuse it afterwards. It is the only assertion here that can tell the two
    apart.
    """
    graph.add("media-bytes-1", content=PNG, mime_type="image/png")
    contact = Contact(tenant_id=workspace.id, name="Asha Rao", phone="+919999999999")
    db_session.add(contact)
    db_session.commit()
    db_session.refresh(contact)

    payload = _webhook(
        workspace,
        kind="image",
        media_id="media-bytes-1",
        mime_type="image/png",
        wamid="wamid.bytes.1",
    )
    await _post(client, payload, monkeypatch)
    row = _media_row(db_session, workspace, "wamid.bytes.1")
    inbound_media.fetch_and_store(db_session, workspace.id, row.id)

    key = (
        db_session.query(MessageMedia.storage_key)
        .filter(
            MessageMedia.tenant_id == workspace.id,
            MessageMedia.message_id == row.message_id,
        )
        .scalar()
    )
    assert key, "the file was fetched but nothing points at it on the volume"
    assert store.read(key) == PNG, "the file is not on the volume before the erasure"

    result = ErasureService(db_session).erase_customer(workspace.id, contact.id)

    assert result.files == 1, result
    with pytest.raises(MediaStoreError):
        store.read(key)

async def test_a_key_with_no_file_behind_it_is_not_counted_as_a_file_removed(
    client: AsyncClient, db_session, workspace, graph, store, monkeypatch
):
    """
    The class again, one step further in: the number is about the volume.

    delete() answers "it is gone" for a file that was never there, which is right
    for its own job and wrong to count. A row whose file had already been lost
    from the volume - a restore that missed it, a disk that filled - was reported
    as a file removed, so the sentence said a photo had been deleted when the
    workspace never had it to delete. The row still goes; the number now counts
    only what the volume actually held.
    """
    graph.add("media-gone-1", content=PNG, mime_type="image/png")
    contact = Contact(tenant_id=workspace.id, name="Asha Rao", phone="+919999999999")
    db_session.add(contact)
    db_session.commit()
    db_session.refresh(contact)

    payload = _webhook(
        workspace,
        kind="image",
        media_id="media-gone-1",
        mime_type="image/png",
        wamid="wamid.gone.1",
    )
    await _post(client, payload, monkeypatch)
    row = _media_row(db_session, workspace, "wamid.gone.1")
    inbound_media.fetch_and_store(db_session, workspace.id, row.id)

    key = (
        db_session.query(MessageMedia.storage_key)
        .filter(
            MessageMedia.tenant_id == workspace.id,
            MessageMedia.message_id == row.message_id,
        )
        .scalar()
    )
    assert key and store.read(key) == PNG

    # The volume loses the file behind the row's back.
    store.delete(key)
    assert not store.exists(key)

    result = ErasureService(db_session).erase_customer(workspace.id, contact.id)

    assert result.files == 0, "a file that was not on the volume was counted as removed"
    assert result.messages == 1, result
    assert (
        db_session.query(MessageMedia).filter(MessageMedia.tenant_id == workspace.id).count() == 0
    )
