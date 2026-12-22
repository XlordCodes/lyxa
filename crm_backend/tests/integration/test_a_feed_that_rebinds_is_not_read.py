# tests/integration/test_a_feed_that_rebinds_is_not_read.py
"""
The class this covers: **a check about one lookup, used to trust a different one.**

The calendar feed fetch resolved the host to check it was public, then handed
the URL to the HTTP client, which resolved it again. A host that answers the
first lookup with a public address and the second with an internal one is the
whole of a DNS-rebinding attack, and the guard never saw the address that was
actually connected to.

The fix checks the socket. The response is opened streamed, so nothing is read
until the peer address of the connection that was made has been looked at: a
feed answered from a private address is refused and its body never read.

What this does not do, and the ledger says so: the request still reaches the
internal address (a GET is sent before the peer can be checked). Nothing it
answers is used, but a rebinding host can still cause a request to an internal
service - which is why the URL allowlist matters and why this is the second
line rather than the only one.
"""

from unittest.mock import MagicMock

import pytest

from app.tasks import activity_tasks

pytestmark = pytest.mark.asyncio


class _Socket:
    def __init__(self, address):
        self._address = address

    def getpeername(self):
        return (self._address, 443)


class _Response:
    """Just enough of a requests response to be read like one."""

    def __init__(self, peer, status_code=200, body=b"BEGIN:VCALENDAR\nEND:VCALENDAR\n"):
        self.status_code = status_code
        self.content = body
        connection = MagicMock()
        connection.sock = _Socket(peer)
        self.raw = MagicMock()
        self.raw._connection = connection
        self.closed = False

    def close(self):
        self.closed = True


@pytest.fixture
def public_dns(monkeypatch):
    """The first lookup answers with a public address, as a rebinding host would."""
    monkeypatch.setattr(
        activity_tasks.socket,
        "getaddrinfo",
        lambda host, port, *args, **kwargs: [(2, 1, 6, "", ("93.184.216.34", 0))],
    )


def test_a_feed_answered_from_a_private_address_is_refused_and_not_read(monkeypatch, public_dns):
    """
    The rebinding case: the guard saw a public address, the connection landed on
    loopback, and the body must not be read.
    """
    response = _Response(peer="127.0.0.1")
    monkeypatch.setattr(activity_tasks.requests, "get", lambda *a, **kw: response)

    with pytest.raises(activity_tasks.FeedRefused) as refusal:
        activity_tasks._fetch("https://feeds.example.com/team.ics")

    assert "private address" in str(refusal.value)
    assert response.closed, "the connection is closed rather than left open"


def test_a_feed_answered_from_a_public_address_is_read(monkeypatch, public_dns):
    """The ordinary case still works, and the body comes back."""
    response = _Response(peer="93.184.216.34")
    monkeypatch.setattr(activity_tasks.requests, "get", lambda *a, **kw: response)

    text = activity_tasks._fetch("https://feeds.example.com/team.ics")

    assert text.startswith("BEGIN:VCALENDAR")


def test_the_first_lookup_still_refuses_a_private_host(monkeypatch):
    """The guard that was already there is unchanged: a private host never gets a request."""
    monkeypatch.setattr(
        activity_tasks.socket,
        "getaddrinfo",
        lambda host, port, *args, **kwargs: [(2, 1, 6, "", ("10.0.0.7", 0))],
    )
    called = []
    monkeypatch.setattr(activity_tasks.requests, "get", lambda *a, **kw: called.append(1))

    with pytest.raises(activity_tasks.FeedRefused):
        activity_tasks._fetch("https://feeds.example.com/team.ics")

    assert called == [], "a request was sent to a host the guard refused"
