# tests/integration/test_a_killed_worker_gets_the_file_back.py
"""
The class this covers: **work a killed worker had started, and whether the
retry finishes it once.**

A file a customer sent is fetched by a worker, not by the webhook: Meta stops
serving the bytes five minutes after it hands out a URL, and a download must not
hold a request open. That means the fetch can be interrupted at any point by the
worker dying - a deploy, an OOM kill, a box going away - and the message has to
come back and finish, exactly once.

Two halves of that:

- **The message comes back.** ``task_acks_late`` acknowledges after the task
  finishes, and ``task_reject_on_worker_lost`` rejects the message when the
  process dies rather than leaving it invisible until the broker's visibility
  timeout runs out. The configuration is asserted here; the real kill needs a
  broker that can run a worker, which the local stand-in cannot (it has no Lua),
  so the kill itself is proven in the hosted job that has a real Redis.
- **The retry finishes it once.** The window that matters is between the bytes
  reaching the store and the row recording where they went. A kill in that
  window used to leave the bytes on the volume with nothing pointing at them,
  and the retry wrote a second copy under a fresh uuid. The file was then on the
  disk twice, and only one of the two was ever deleted when the customer asked
  for their data to be erased.
"""

import pytest

from app.core.celery_app import celery_app
from app.models.chat import ChatMessage, Conversation
from app.models.crm import Contact
from app.models.message_media import STATE_PENDING, STATE_STORED, MessageMedia
from app.models.tenant import Tenant
from app.services import inbound_media
from app.services.media_store import VolumeMediaStore


PNG = bytes.fromhex(
    "89504e470d0a1a0a0000000d4948445200000001000000010802000000907753de"
    "0000000c49444154789c63f8cfc0000003010100c9fe92ef0000000049454e44ae426082"
)


def test_a_killed_worker_message_is_rejected_rather_than_left_invisible():
    """
    The broker half. Without ``task_reject_on_worker_lost`` a message a dead
    worker held stays invisible for the visibility timeout (an hour by default)
    before anything retries it.
    """
    conf = celery_app.conf
    assert conf.task_acks_late is True
    assert conf.task_reject_on_worker_lost is True
    # One job in flight per slot: a batch cannot pile up behind a slot that died.
    assert conf.worker_prefetch_multiplier == 1


@pytest.fixture
def store(tmp_path, monkeypatch):
    media_store = VolumeMediaStore(root=tmp_path / "media")
    monkeypatch.setattr(inbound_media, "media_store", media_store)
    return media_store


@pytest.fixture
def graph(monkeypatch):
    """Meta's two endpoints, answered from a dict rather than the network."""

    class Client:
        def get_media_metadata(self, token, media_id):
            return {"url": f"http://stub/{media_id}", "mime_type": "image/png", "file_size": len(PNG)}

        def download_media(self, token, url, limit):
            return PNG, "image/png"

    monkeypatch.setattr(inbound_media, "whatsapp_client", Client())
    monkeypatch.setattr(
        inbound_media, "whatsapp_credentials", lambda db, tenant_id: ("1234500001", "test-token")
    )
    return Client()


@pytest.fixture
def row(db_session):
    tenant = Tenant(name="Killed Worker Workspace")
    tenant.wa_phone_number_id = "1234500001"
    tenant.wa_access_token = "test-token"
    db_session.add(tenant)
    db_session.commit()
    db_session.refresh(tenant)

    contact = Contact(tenant_id=tenant.id, name="Customer", phone="919999999999")
    db_session.add(contact)
    db_session.commit()
    db_session.refresh(contact)

    conversation = Conversation(tenant_id=tenant.id, customer_number="919999999999")
    db_session.add(conversation)
    db_session.commit()
    db_session.refresh(conversation)

    message = ChatMessage(
        tenant_id=tenant.id,
        conversation_id=conversation.id,
        message_id="wamid.killed.1",
        from_number="919999999999",
        text="Photo",
        message_type="image",
    )
    db_session.add(message)
    db_session.commit()
    db_session.refresh(message)

    media = MessageMedia(
        tenant_id=tenant.id,
        message_id=message.id,
        wamid=message.message_id,
        provider_media_id="media-killed-1",
        kind="image",
        mime_type="image/png",
        state=STATE_PENDING,
    )
    db_session.add(media)
    db_session.commit()
    db_session.refresh(media)
    return media


def _files_on_the_volume(store: VolumeMediaStore):
    root = store.root
    return sorted(p.name for p in root.rglob("*") if p.is_file())


@pytest.mark.asyncio
async def test_a_kill_between_the_bytes_and_the_row_leaves_one_file(
    db_session, store, graph, row, monkeypatch
):
    """
    The window: the bytes are written, then the process dies before the row is
    committed. The retry must finish the job by writing over those bytes, not
    beside them, and the file must end up stored once.
    """
    real_put = store.put

    def put_then_die(key, content):
        real_put(key, content)
        # The process goes away here: the write landed, the commit did not.
        raise SystemExit("worker killed before the row was committed")

    monkeypatch.setattr(store, "put", put_then_die)
    with pytest.raises(SystemExit):
        inbound_media.fetch_and_store(db_session, row.tenant_id, row.id)

    # The session never committed, so the row is still pending and no key was
    # recorded - the state the retry wakes up to.
    db_session.rollback()
    still_pending = db_session.get(MessageMedia, row.id)
    assert still_pending.state == STATE_PENDING
    assert still_pending.storage_key is None
    assert len(_files_on_the_volume(store)) == 1, "the bytes that landed are there"

    monkeypatch.setattr(store, "put", real_put)
    stored = inbound_media.fetch_and_store(db_session, row.tenant_id, row.id)

    assert stored.state == STATE_STORED
    assert stored.storage_key is not None
    files = _files_on_the_volume(store)
    assert len(files) == 1, f"one file, not two: {files}"
    assert files[0] == stored.storage_key.split("/")[-1]
    # And what the row points at is the whole file, not a partial write.
    assert store.read(stored.storage_key) == PNG
