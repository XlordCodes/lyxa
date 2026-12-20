# app/core/client_ip.py
"""
The caller's address, in one place.

Behind a proxy - Railway, or anything else that terminates TLS in front of the
app - the socket peer is the proxy, so every per-IP counter becomes one bucket
for the whole world: twenty wrong passwords from one attacker lock sign-in for
every workspace, and five junk reset tokens stop every password reset. That was
found by the red team and proved end to end.

The trust decision is not made here. It is made once, by the server, with
uvicorn's ``--proxy-headers``: uvicorn reads ``X-Forwarded-For`` only when the
connecting peer is listed in ``FORWARDED_ALLOW_IPS``, and otherwise keeps the
socket peer. Two consequences, both deliberate:

* ``request.client.host`` is already the resolved client by the time a route
  sees it, so no route reads a header itself. A header read in a route is a
  header anyone can send.
* ``FORWARDED_ALLOW_IPS`` must name the proxy's address, never ``*``. With ``*``
  any peer can claim any address. The Dockerfile starts uvicorn with the flag
  and the list comes from the environment, so a deployment that has not set it
  keeps the socket peer - which is wrong behind a proxy, but wrong in the safe
  direction (everyone shares one bucket) rather than the spoofable one.

DEPLOYMENT REQUIREMENT, and it is the proxy's job, not this app's: the proxy must
strip any incoming ``X-Forwarded-For`` from the client and set its own. If it
forwards the client's header unchanged, a client can name itself and skip every
per-IP limit. Uvicorn cannot tell those two cases apart - the peer is trusted
either way - so this is documented rather than guessed at.
"""

from typing import Optional

#: What a route sees when there is no client at all (an in-process call, a test
#: without a transport). A string rather than None because every caller counts
#: against a key, and a None key would merge every such call into one bucket.
UNKNOWN = "unknown"


def client_ip(request) -> str:
    """The address the server resolved, or ``"unknown"``."""
    peer = getattr(request, "client", None)
    host: Optional[str] = getattr(peer, "host", None) if peer is not None else None
    return host or UNKNOWN


def is_loopback(address: str) -> bool:
    """Whether an address is this machine talking to itself.

    Used by the tests that prove the two directions of the proxy trust: a header
    from a loopback peer is honoured only when the deployment said loopback is
    the proxy, and never otherwise.
    """
    return address in ("127.0.0.1", "::1", "localhost")
