# tests/integration/test_a_calendar_feed_cannot_be_rebound.py
"""
The class this covers: **a check about the name, when the danger is the address.**

A calendar feed is a URL somebody types into the product, and the worker fetches
it. The guard reads the host, resolves it, and refuses anything that is not a
public address. That guard is a statement about the name at the moment it was
read. The connection that follows resolves the name again, and a host under an
attacker's control can answer the first lookup with a public address and the
second with an internal one - the whole of a DNS-rebinding attack. Every check
about the name passes, and the request lands on 127.0.0.1 or on a database.

So the guard is not the last word: the response's own socket is asked what it
connected to, and the body is only read if that address is public. This file
holds that to a resolver we control, which answers public on the first lookup
and loopback on the second, against a real HTTP server on loopback. Nothing
here needs the internet.
"""

import http.server
import socket
import threading

import pytest

from app.tasks import activity_tasks
from app.tasks.activity_tasks import FeedRefused, _fetch

CALENDAR = (
    b"BEGIN:VCALENDAR\r\n"
    b"VERSION:2.0\r\n"
    b"BEGIN:VEVENT\r\n"
    b"UID:rebind@example.test\r\n"
    b"DTSTART:20261223T090000Z\r\n"
    b"SUMMARY:An event that should never be stored\r\n"
    b"END:VEVENT\r\n"
    b"END:VCALENDAR\r\n"
)


@pytest.fixture
def a_feed_on_loopback():
    """A real HTTP server on 127.0.0.1 that serves a calendar, and counts reads."""
    reads = []

    class Handler(http.server.BaseHTTPRequestHandler):
        def do_GET(self):  # noqa: N802 - the name http.server calls
            reads.append(self.path)
            self.send_response(200)
            self.send_header("Content-Type", "text/calendar")
            self.send_header("Content-Length", str(len(CALENDAR)))
            self.end_headers()
            self.wfile.write(CALENDAR)

        def log_message(self, *args):  # noqa: D102 - quiet
            pass

    server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        yield server.server_address[1], reads
    finally:
        server.shutdown()
        server.server_close()
        thread.join(timeout=5)


def _resolver(public="93.184.216.34", private="127.0.0.1"):
    """
    The rebinding host, as a resolver we control.

    The guard's lookup is the one with no port (`getaddrinfo(host, None)`); the
    HTTP client's lookup carries the port it is about to connect to. So the
    guard is answered a public address and the client is answered loopback,
    which is exactly what a host that changes its answer between the check and
    the connection does.
    """
    calls = {"n": 0}

    def resolve(host, port=None, *args, **kwargs):
        calls["n"] += 1
        address = public if port is None else private
        return [(socket.AF_INET, socket.SOCK_STREAM, 6, "", (address, port or 0))]

    resolve.calls = calls
    return resolve


def test_a_host_that_answers_public_then_private_is_refused(
    monkeypatch, a_feed_on_loopback
):
    """
    The rebinding attack, run against this code.

    The first lookup - the guard's - answers a public address, so the URL is
    allowed. The second - the HTTP client's - answers loopback, where a server is
    listening. The connection is made, and then refused because the socket says
    it is talking to 127.0.0.1, before the body is read.
    """
    port, reads = a_feed_on_loopback
    resolver = _resolver()
    monkeypatch.setattr(activity_tasks.socket, "getaddrinfo", resolver)

    with pytest.raises(FeedRefused) as refused:
        _fetch(f"http://feeds.example.test:{port}/calendar.ics")

    assert "private address" in str(refused.value), str(refused.value)
    assert resolver.calls["n"] >= 2, (
        "the client did not resolve the name again, so this test never made the "
        "second lookup the attack depends on"
    )
    # The request itself does reach the internal server - the connection is
    # made before anything about it can be checked. What the check refuses
    # is using the answer, which is the part that carries data out.
    assert len(reads) <= 1, reads


def test_a_public_peer_is_read(monkeypatch, a_feed_on_loopback):
    """
    The check refuses the wrong connection, not every connection.

    The same loopback server, with the peer read as a public address, is fetched
    and its calendar returned: a guard that refused everything would pass the
    test above and be useless.
    """
    port, reads = a_feed_on_loopback
    monkeypatch.setattr(
        activity_tasks, "_connected_address", lambda response: "93.184.216.34"
    )
    monkeypatch.setattr(activity_tasks.socket, "getaddrinfo", _resolver())

    body = _fetch(f"http://feeds.example.test:{port}/calendar.ics")

    assert "BEGIN:VCALENDAR" in body
    assert reads == ["/calendar.ics"]


def test_the_socket_is_readable_here(monkeypatch, a_feed_on_loopback):
    """
    The refusal above only works if the peer can be read off the response.

    `_connected_address` reaches into the HTTP client's socket, and on a client
    version where that path changes it returns None - and a None peer is not a
    refusal, so the guard quietly does nothing. This is the check that says the
    read works in this environment, so the test above is proving a refusal rather
    than passing because the body was never reached.
    """
    port, _ = a_feed_on_loopback
    import requests

    response = requests.get(
        f"http://127.0.0.1:{port}/calendar.ics", stream=True, timeout=10
    )
    try:
        assert activity_tasks._connected_address(response) == "127.0.0.1", (
            "the peer address cannot be read from this HTTP client, so the "
            "private-address refusal is not happening"
        )
    finally:
        response.close()
