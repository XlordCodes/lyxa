# tests/integration/test_a_worker_killed_mid_fetch_comes_back.py
"""
The claim the inbound-media retry rests on: **a worker killed while it is
fetching a file has its message come back, and the file is stored once.**

The other test in this area (``test_a_killed_worker_gets_the_file_back.py``)
proves the second half - the bytes are named for the row, so a retry writes over
its own file instead of beside it - by provoking the crash window directly. That
is a simulation of a kill, and the difference matters: a wrapped ``put()`` that
raises is not a process that dies. A killed process leaves the broker holding a
message nobody acknowledged, and only a real worker on a real broker can show
what the broker then does with it.

So this test does the real thing, in the job that has a real Redis:

1. start a worker on the configured broker, one child, one job at a time;
2. publish ``fetch_inbound_media`` for a row that exists in the database;
3. the provider stub answers the lookup, then holds the download open;
4. kill the child process that is inside that download - ``SIGKILL``, the same
   thing an OOM killer or a deploy does;
5. release the held request, and prove the file is stored, once, and that the
   provider was asked for the bytes twice: once by the worker that died, once by
   the worker that took the message back.

Where the broker cannot run a worker at all, the test skips rather than passing
quietly: the local stand-in is a small Python process with no Lua, so Celery
cannot start on it. A skip is honest; a green would not be.
"""

import os
import shutil
import subprocess
import sys
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

import pytest
import redis
from sqlalchemy import create_engine, text
from sqlalchemy.orm import sessionmaker

from app.core.config import settings

PNG = bytes.fromhex(
    "89504e470d0a1a0a0000000d4948445200000001000000010802000000907753de"
    "0000000c49444154789c63f8cfc0000003010100c9fe92ef0000000049454e44ae426082"
)

BACKEND = Path(__file__).resolve().parents[2]


def _broker():
    """The configured broker, if it is one that can actually run a worker."""
    client = redis.Redis(
        host=settings.REDIS_HOST, port=settings.REDIS_PORT, db=settings.REDIS_DB,
        socket_connect_timeout=1, socket_timeout=1,
    )
    try:
        client.execute_command("EVAL", "return 1", 0)
    except Exception as exc:  # noqa: BLE001 - any failure means "not this broker"
        pytest.skip(f"the broker here cannot run a worker: {exc}")
    return client


def _committed_session():
    """
    A session whose commits another process can see.

    The suite's ``db_session`` holds one transaction open and rolls it back, so a
    worker in another process would look for a row that does not exist yet. This
    test writes for real and deletes what it wrote.
    """
    engine = create_engine(settings.DATABASE_URL, future=True)
    return engine, sessionmaker(bind=engine, future=True)()


@pytest.fixture
def row():
    """
    A pending media row, committed for real.

    Written through the models, not by hand: ``wa_access_token`` is a Fernet
    column, and a plaintext INSERT gives the worker a token it cannot decrypt,
    which fails the fetch before it reaches the provider. The first version of
    this test did exactly that and failed in the hosted job with no download
    ever starting.
    """
    from app.models.chat import ChatMessage, Conversation
    from app.models.crm import Contact
    from app.models.message_media import MessageMedia
    from app.models.tenant import Tenant

    engine, db = _committed_session()
    tenant = None
    try:
        tenant = Tenant(name="Killed Worker")
        tenant.wa_phone_number_id = "1234500009"
        tenant.wa_access_token = "test-token"
        db.add(tenant)
        db.commit()
        db.refresh(tenant)

        contact = Contact(tenant_id=tenant.id, name="Customer", phone="919999999998")
        db.add(contact)
        db.commit()
        db.refresh(contact)

        conversation = Conversation(tenant_id=tenant.id, customer_number="919999999998")
        db.add(conversation)
        db.commit()
        db.refresh(conversation)

        message = ChatMessage(
            tenant_id=tenant.id, conversation_id=conversation.id, message_id="wamid.killed.real",
            from_number="919999999998", text="Photo", message_type="image",
        )
        db.add(message)
        db.commit()
        db.refresh(message)

        media = MessageMedia(
            tenant_id=tenant.id, message_id=message.id, wamid="wamid.killed.real",
            provider_media_id="media-killed-real", kind="image", mime_type="image/png",
            state="pending",
        )
        db.add(media)
        db.commit()
        db.refresh(media)

        yield {"tenant_id": tenant.id, "media_id": media.id}
    finally:
        if tenant is not None:
            db.execute(text("DELETE FROM message_media WHERE tenant_id = :t"), {"t": tenant.id})
            db.execute(text("DELETE FROM chat_messages WHERE tenant_id = :t"), {"t": tenant.id})
            db.execute(text("DELETE FROM conversations WHERE tenant_id = :t"), {"t": tenant.id})
            db.execute(text("DELETE FROM contacts WHERE tenant_id = :t"), {"t": tenant.id})
            db.execute(text("DELETE FROM tenants WHERE id = :t"), {"t": tenant.id})
            db.commit()
        db.close()
        engine.dispose()


@pytest.fixture
def provider(tmp_path):
    """
    Meta's two endpoints, with the download held open until the test lets go.

    The hold is the point: it puts the worker inside the fetch, which is where a
    kill has to land for this to prove anything.
    """
    downloads = []
    started = threading.Event()
    release = threading.Event()

    class Handler(BaseHTTPRequestHandler):
        def do_GET(self):  # noqa: N802 - http.server's name
            parts = self.path.split("?")[0].strip("/").split("/")
            if parts[0] == "download":
                downloads.append(time.time())
                if len(downloads) == 1:
                    started.set()
                    release.wait(timeout=60)
                self.send_response(200)
                self.send_header("Content-Type", "image/png")
                self.send_header("Content-Length", str(len(PNG)))
                self.end_headers()
                self.wfile.write(PNG)
                return
            body = (
                '{"id": "media-killed-real", "url": "http://127.0.0.1:%d/download/x", '
                '"mime_type": "image/png", "file_size": %d}' % (self.server.server_port, len(PNG))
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
    yield {
        "url": f"http://127.0.0.1:{server.server_port}",
        "downloads": downloads,
        "started": started,
        "release": release,
    }
    release.set()
    server.shutdown()
    server.server_close()


def _start_worker(provider_url: str, files: Path, log_path: Path) -> subprocess.Popen:
    env = os.environ.copy()
    env["WHATSAPP_GRAPH_BASE_URL"] = provider_url
    env["FILE_STORAGE_DIR"] = str(files)
    env["PYTHONUNBUFFERED"] = "1"
    log = log_path.open("wb")
    process = subprocess.Popen(
        [
            sys.executable, "-m", "celery", "-A", "app.core.celery_app", "worker",
            "--loglevel=INFO", "--pool=prefork", "--concurrency=1",
            "--without-gossip", "--without-mingle", "--without-heartbeat",
            "--prefetch-multiplier=1", "-Q", "celery",
        ],
        cwd=str(BACKEND), env=env, stdout=log, stderr=subprocess.STDOUT,
    )
    process._log = log  # type: ignore[attr-defined]
    return process


def _wait_for(predicate, timeout, what):
    deadline = time.time() + timeout
    while time.time() < deadline:
        if predicate():
            return True
        time.sleep(0.2)
    raise AssertionError(f"timed out waiting for {what}")


def _children_of(pid: int):
    out = subprocess.run(["pgrep", "-P", str(pid)], capture_output=True, text=True)
    return [int(p) for p in out.stdout.split()]


def test_a_worker_killed_inside_the_fetch_leaves_the_file_stored_once(tmp_path, row, provider):
    _broker()
    files = tmp_path / "files"
    files.mkdir()
    log_path = tmp_path / "worker.log"

    worker = _start_worker(provider["url"], files, log_path)
    try:
        _wait_for(lambda: "ready" in log_path.read_text(errors="ignore").lower(), 60, "the worker to be ready")

        from app.tasks.whatsapp_tasks import fetch_inbound_media

        fetch_inbound_media.apply_async((row["tenant_id"], row["media_id"]), queue="celery")

        if not provider["started"].wait(timeout=60):
            log = log_path.read_text(errors="ignore")[-4000:]
            raise AssertionError(f"the worker never began the download. Worker log:\n{log}")

        # The kill: the child that is inside the download, not the parent that
        # supervises it. This is the process an OOM killer or a deploy takes.
        children = _children_of(worker.pid)
        assert children, "the worker has no child to kill"
        for child in children:
            os.kill(child, 9)
        provider["release"].set()

        _wait_for(lambda: len(provider["downloads"]) >= 2, 90, "the message to come back to a worker")

        engine, db = _committed_session()
        try:
            def stored():
                return db.execute(
                    text("SELECT state, storage_key FROM message_media WHERE id = :i"),
                    {"i": row["media_id"]},
                ).one_or_none()

            _wait_for(lambda: (stored() or (None,))[0] == "stored", 90, "the file to be stored")
            state, storage_key = stored()
        finally:
            db.close()
            engine.dispose()

        assert state == "stored"
        kept = [p for p in files.rglob("*") if p.is_file()]
        assert len(kept) == 1, f"one file, not two: {kept}"
        assert kept[0].name == storage_key.split("/")[-1]
        assert kept[0].read_bytes() == PNG
        assert len(provider["downloads"]) >= 2, "the provider was asked twice: the dead worker and the retry"
    finally:
        worker.terminate()
        try:
            worker.wait(timeout=20)
        except subprocess.TimeoutExpired:
            worker.kill()
        getattr(worker, "_log").close()
        if os.environ.get("KEEP_WORKER_LOG") != "1":
            shutil.rmtree(tmp_path, ignore_errors=True)
