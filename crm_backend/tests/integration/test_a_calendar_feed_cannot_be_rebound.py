# A calendar feed cannot be rebound
#
# The class this covers: **a check about the name, when the danger is the address.**
#
# A calendar feed is a URL somebody types into the product, and the worker fetches
# it. Reading the host and resolving it refuses a name that lands on a private
# address - but that is a statement about the name at the moment it was read. If
# the URL is then handed to an HTTP client, the client resolves the name again, and
# a host under an attacker's control can answer the first lookup with a public
# address and the second with an internal one. Every check about the name passes
# and the request lands on 127.0.0.1.
#
# So the fetch resolves once and connects to the address it checked. A second,
# different answer cannot move the connection, because there is no second answer:
# the name is not consulted again. These tests hold both halves - a private name is
# refused before anything is connected, and a public name is fetched from the
# address that was checked.
#
# Nothing here needs the internet: the resolver is ours and the server is on
# loopback.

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


def _resolver(address, calls=None):
    """A resolver under our control, counting its lookups."""

    def resolve(host, port=None, *args, **kwargs):
        if calls is not None:
            calls.append(host)
        return [(socket.AF_INET, socket.SOCK_STREAM, 6, "", (address, port or 0))]

    return resolve


def test_a_name_that_resolves_to_a_private_address_never_connects(
    monkeypatch, a_feed_on_loopback
):
    """
    A private answer is refused before a socket exists.

    This is the half the old design could not do: it made the connection and then
    refused to read the answer. The server here counts reads, and the count is the
    assertion - a request that never left is the only version of this that is not
    an SSRF.
    """
    port, reads = a_feed_on_loopback
    monkeypatch.setattr(activity_tasks.socket, "getaddrinfo", _resolver("127.0.0.1"))

    with pytest.raises(FeedRefused) as refused:
        _fetch(f"http://feeds.example.test:{port}/calendar.ics")

    assert "not a public address" in str(refused.value), str(refused.value)
    assert reads == [], f"the request reached the internal server anyway: {reads}"


def test_the_name_is_resolved_once_and_the_socket_goes_to_that_address(
    monkeypatch, a_feed_on_loopback
):
    """
    A public name is fetched from the address that was checked, not resolved again.

    The second lookup is the whole of the attack, so the count is the assertion:
    one lookup, and the connection asked for the address that lookup returned.
    """
    port, reads = a_feed_on_loopback
    lookups = []
    monkeypatch.setattr(
        activity_tasks.socket, "getaddrinfo", _resolver("93.184.216.34", lookups)
    )
    asked = []

    def connect(host, address, port_number, timeout, secure):
        asked.append((host, address, port_number, secure))
        # The test's own server stands in for the public address: the assertion is
        # about which address was asked for, not about who answers. The socket is
        # built directly because the resolver is patched, so create_connection
        # would ask it again and go to the fake public address.
        sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        sock.settimeout(timeout)
        sock.connect(("127.0.0.1", port))
        return sock

    body = _fetch(f"http://feeds.example.test:{port}/calendar.ics", connect=connect)

    assert "BEGIN:VCALENDAR" in body
    assert reads == ["/calendar.ics"]
    assert lookups == ["feeds.example.test"], lookups
    assert asked == [("feeds.example.test", "93.184.216.34", port, False)], asked


def test_a_redirect_is_not_followed(monkeypatch):
    """
    A 3xx is refused rather than followed.

    A redirect is how a public URL becomes an internal one after the check has
    already passed, which is the same attack by a different route.
    """
    monkeypatch.setattr(activity_tasks.socket, "getaddrinfo", _resolver("93.184.216.34"))

    class Redirecting(http.server.BaseHTTPRequestHandler):
        def do_GET(self):  # noqa: N802
            self.send_response(302)
            self.send_header("Location", "http://127.0.0.1:1/private")
            self.end_headers()

        def log_message(self, *args):  # noqa: D102
            pass

    server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Redirecting)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        def connect(host, address, port_number, timeout, secure):
            sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
            sock.settimeout(timeout)
            sock.connect(("127.0.0.1", server.server_address[1]))
            return sock

        with pytest.raises(FeedRefused) as refused:
            _fetch("http://feeds.example.test/calendar.ics", connect=connect)
    finally:
        server.shutdown()
        server.server_close()
        thread.join(timeout=5)

    assert "answered 302" in str(refused.value), str(refused.value)


def test_a_body_over_the_cap_is_refused_as_it_is_read(monkeypatch):
    """
    The cap is applied while reading, not after.

    A feed is written by whoever controls the host, so "it is only a calendar" is
    their claim, not a fact. Reading to the end and then measuring would let a
    single feed fill the worker's memory before the length was ever looked at.
    """
    from app.tasks import activity_tasks as tasks

    huge = b"x" * (tasks.MAX_FEED_BYTES + 10)

    class Big(http.server.BaseHTTPRequestHandler):
        def do_GET(self):  # noqa: N802
            self.send_response(200)
            self.send_header("Content-Length", str(len(huge)))
            self.end_headers()
            self.wfile.write(huge)

        def log_message(self, *args):  # noqa: D102
            pass

    server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Big)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        monkeypatch.setattr(
            activity_tasks.socket, "getaddrinfo", _resolver("93.184.216.34")
        )

        def connect(host, address, port_number, timeout, secure):
            sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
            sock.settimeout(timeout)
            sock.connect(("127.0.0.1", server.server_address[1]))
            return sock

        with pytest.raises(FeedRefused) as refused:
            _fetch("http://feeds.example.test/big.ics", connect=connect)
    finally:
        server.shutdown()
        server.server_close()
        thread.join(timeout=5)

    assert "too large" in str(refused.value), str(refused.value)


def test_the_socket_is_closed_when_the_status_is_not_ok(monkeypatch):
    """A refused status must not leave the connection open behind it."""
    closed = []

    class FakeSocket:
        def __init__(self, reply):
            self._reply = reply
            self._sent = b""

        def sendall(self, data):
            self._sent += data

        def makefile(self, *args, **kwargs):
            import io

            return io.BytesIO(self._reply)

        def close(self):
            closed.append(True)

    monkeypatch.setattr(
        activity_tasks.socket, "getaddrinfo", _resolver("93.184.216.34")
    )
    reply = b"HTTP/1.1 500 Server Error\r\nContent-Length: 0\r\n\r\n"

    def connect(host, address, port_number, timeout, secure):
        return FakeSocket(reply)

    with pytest.raises(FeedRefused) as refused:
        _fetch("http://feeds.example.test/calendar.ics", connect=connect)

    assert "answered 500" in str(refused.value), str(refused.value)
    assert closed == [True], "the socket was left open"


def test_an_https_url_asks_for_tls_against_the_hostname(monkeypatch):
    """
    The address is what is connected to; the name is what the certificate is checked
    against. Pinning the address must not turn into skipping the certificate.
    """
    monkeypatch.setattr(
        activity_tasks.socket, "getaddrinfo", _resolver("93.184.216.34")
    )
    asked = []

    class FakeSocket:
        def sendall(self, data):
            pass

        def makefile(self, *args, **kwargs):
            import io

            return io.BytesIO(b"HTTP/1.1 500 nope\r\nContent-Length: 0\r\n\r\n")

        def close(self):
            pass

    def connect(host, address, port_number, timeout, secure):
        asked.append((host, address, port_number, secure))
        return FakeSocket()

    with pytest.raises(FeedRefused):
        _fetch("https://feeds.example.com/calendar.ics", connect=connect)

    assert asked == [("feeds.example.com", "93.184.216.34", 443, True)], asked
