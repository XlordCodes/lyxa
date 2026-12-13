# tests/integration/test_reauth.py
"""
The destructive half of the product asks for the password again.

A stolen session token is enough to do everything a person can do, and the worst
of those actions - deleting a customer, erasing their conversation, handing
somebody a role - are the ones nobody notices until later. These tests check
that every such route refuses a caller who has only the token, that a wrong
password is refused too, and that the refusal leaves the record where it was.

They also check the other direction: with the right password the route still
works, because a gate that refuses everything is not a gate.
"""

import pytest
from httpx import AsyncClient

from app.models.crm import Contact, Deal
from app.models.ingest_key import IngestKey
from tests.conftest import CONFIRM_PASSWORD, confirmed
from tests.integration.test_tenant_sweep import BODY_FOR, QUERY_FOR, _url, sweep  # noqa: F401

pytestmark = pytest.mark.asyncio

#: Every route that deletes a record or moves authority, with the reason it is
#: on the list. A new destructive route that is not here fails the check below.
CONFIRMATION_ROUTES = [
    ("DELETE", "/v1/api/contacts/{contact_id}"),
    ("DELETE", "/v1/api/deals/{deal_id}"),
    ("DELETE", "/v1/api/segments/{segment_id}"),
    ("DELETE", "/v1/api/ingest-keys/{key_id}"),
    ("DELETE", "/v1/api/privacy/customers/{contact_id}"),
    ("DELETE", "/v1/api/auth/users/{user_id}"),
    ("POST", "/v1/api/roles/users/{user_id}/assign"),
    ("POST", "/v1/api/leads/bulk-delete"),
]

#: Destructive routes that deliberately do not ask for the password, each with
#: the reason. A delete that is missing from both lists fails the check below,
#: so a new one has to be thought about rather than inherited.
EXEMPT = {
    ("DELETE", "/v1/api/messages/{message_id}"): (
        "Removes one message from one thread, at the size a person clicks while "
        "reading the inbox. Asking for a password on every such click would "
        "train people to type it without reading why."
    ),
}


def _call(workspace, method: str, path: str):
    params = [name for name in _params(path)]
    url = _url(path, {name: workspace.value_for(name, method, path) for name in params}, QUERY_FOR.get((method, path)))
    return url, BODY_FOR.get((method, path))


def _params(path: str):
    import re

    return re.findall(r"\{(\w+)\}", path)


async def test_every_destructive_route_refuses_a_caller_without_the_password(
    client: AsyncClient, sweep  # noqa: F811
):
    a, _ = sweep
    offenders = []

    for method, path in CONFIRMATION_ROUTES:
        url, body = _call(a, method, path)
        res = await client.request(method, url, json=body, headers=a.headers | {"X-Confirm-Password": ""})
        if res.status_code != 403:
            offenders.append(f"{method} {path} -> {res.status_code} without a password")
            continue
        if "password again" not in res.json().get("detail", "").lower():
            offenders.append(f"{method} {path} -> 403 without saying why: {res.text}")

    assert offenders == [], "\n".join(offenders)


async def test_a_wrong_password_is_refused_and_changes_nothing(
    client: AsyncClient, db_session, sweep  # noqa: F811
):
    a, _ = sweep
    before = (
        db_session.query(Contact).filter(Contact.tenant_id == a.tenant.id).count(),
        db_session.query(Deal).filter(Deal.tenant_id == a.tenant.id).count(),
        db_session.query(IngestKey).filter(IngestKey.tenant_id == a.tenant.id).count(),
    )

    for method, path in CONFIRMATION_ROUTES:
        url, body = _call(a, method, path)
        res = await client.request(
            method, url, json=body, headers=a.headers | {"X-Confirm-Password": "not-my-password"}
        )
        assert res.status_code == 403, f"{method} {path} answered {res.status_code}"
        assert "does not match" in res.json()["detail"].lower(), res.text

    db_session.expire_all()
    after = (
        db_session.query(Contact).filter(Contact.tenant_id == a.tenant.id).count(),
        db_session.query(Deal).filter(Deal.tenant_id == a.tenant.id).count(),
        db_session.query(IngestKey).filter(IngestKey.tenant_id == a.tenant.id).count(),
    )
    assert after == before, "a refused destructive call still deleted something"


async def test_the_right_password_lets_the_delete_through(
    client: AsyncClient, db_session, sweep  # noqa: F811
):
    """
    The other half of the gate: it must not become a blanket refusal.

    The sweep's headers already carry the password; this sends them as they are
    and expects the contact to be gone.
    """
    a, _ = sweep
    # A contact of its own: the sweep's contact has an invoice in its name, so
    # deleting it is a 409 about the invoice and not about the password.
    created = await client.post(
        "/v1/api/contacts",
        json={"name": "Deletable Customer", "phone": "+15550007777"},
        headers=a.headers,
    )
    assert created.status_code in (200, 201), created.text
    contact_id = created.json()["id"]

    res = await client.delete(f"/v1/api/contacts/{contact_id}", headers=confirmed(a.headers))

    assert res.status_code == 200, res.text
    db_session.expire_all()
    assert db_session.get(Contact, contact_id) is None


async def test_the_password_is_not_kept_on_the_record_it_changed(
    client: AsyncClient, db_session, sweep  # noqa: F811
):
    """
    A password in a header is a password the server must not echo back.

    The response to a confirmed delete is the route's own answer; nothing in it
    repeats what the caller sent.
    """
    a, _ = sweep
    contact_id = a.value_for("contact_id", "DELETE", "/v1/api/contacts/{contact_id}")

    res = await client.delete(f"/v1/api/contacts/{contact_id}", headers=confirmed(a.headers))

    assert CONFIRM_PASSWORD not in res.text


def test_every_delete_route_is_either_confirmed_or_exempt_with_a_reason():
    """
    The list above is hand-written, so it can fall behind the route table.

    This reads the routes the app actually serves and fails when a delete is in
    neither list, which is what makes the coverage a rule rather than a habit.
    """
    from app.main import app

    destructive = set()
    for route in app.routes:
        methods = getattr(route, "methods", None) or set()
        path = getattr(route, "path", "")
        for method in methods:
            if method == "DELETE":
                destructive.add((method, path))

    covered = set(CONFIRMATION_ROUTES) | set(EXEMPT)
    missing = sorted(destructive - covered)

    assert missing == [], (
        "These delete routes neither ask for the password again nor say why not:\n"
        + "\n".join(f"  {method} {path}" for method, path in missing)
    )


async def test_the_browser_is_allowed_to_send_the_password_header(client: AsyncClient):
    """
    A header the browser cannot send is a refusal that never reaches the server.

    The password goes in a custom header, and a custom header is what a browser
    asks permission for first. Without it on the allowed list the request dies at
    the preflight and the screen shows a network error, which reads as a broken
    app rather than as "wrong password".
    """
    res = await client.options(
        "/v1/api/contacts/1",
        headers={
            "Origin": "http://localhost:5173",
            "Access-Control-Request-Method": "DELETE",
            "Access-Control-Request-Headers": "x-confirm-password",
        },
    )

    assert res.status_code in (200, 204), res.text
    allowed = res.headers.get("access-control-allow-headers", "").lower()
    assert "x-confirm-password" in allowed, allowed


async def test_handing_a_lead_to_somebody_else_needs_the_password(
    client: AsyncClient, db_session, sweep  # noqa: F811
):
    """
    Reassigning a lead moves a customer from one person's book to another's.

    Deleting one already asks for the password; changing who owns it did not,
    and it is the same kind of act: it decides who follows up, who gets credited
    and whose name is on the record from then on.
    """
    from app.models.crm import Lead

    import uuid

    from app.authentication.hashing import hash_password
    from app.models.auth import Role, User

    a, _ = sweep
    lead = db_session.query(Lead).filter(Lead.tenant_id == a.tenant.id).first()
    assert lead is not None
    original_owner = lead.owner_id

    # A second person in the same workspace: a lead can only be handed to
    # somebody who can see it.
    role = db_session.query(Role).filter(Role.tenant_id == a.tenant.id).first()
    colleague = User(
        email=f"colleague_{uuid.uuid4().hex[:6]}@example.com",
        hashed_password=hash_password("Colleague-Passw0rd!"),
        name="Colleague",
        tenant_id=a.tenant.id,
        role_id=role.id,
    )
    db_session.add(colleague)
    db_session.commit()
    db_session.refresh(colleague)
    other_owner = colleague.id

    url = f"/v1/api/leads/{lead.id}"

    # The sweep's headers already carry the password, so take it off for the
    # call that is meant to be missing it.
    bare = {k: v for k, v in a.headers.items() if k.lower() != "x-confirm-password"}
    without = await client.patch(url, json={"owner_id": other_owner}, headers=bare)
    assert without.status_code == 403, (without.status_code, without.text)
    assert "password again" in without.json()["detail"].lower(), without.text

    wrong = await client.patch(
        url,
        json={"owner_id": other_owner},
        headers=a.headers | {"X-Confirm-Password": "not-my-password"},
    )
    assert wrong.status_code == 403, (wrong.status_code, wrong.text)

    db_session.expire_all()
    unchanged = db_session.get(Lead, lead.id)
    assert unchanged.owner_id == original_owner, "a refused transfer still moved the lead"

    right = await client.patch(url, json={"owner_id": other_owner}, headers=a.headers)
    assert right.status_code == 200, (right.status_code, right.text)
    db_session.expire_all()
    assert db_session.get(Lead, lead.id).owner_id == other_owner


async def test_editing_a_lead_without_moving_it_does_not_ask(
    client: AsyncClient, db_session, sweep  # noqa: F811
):
    """A name is easy to put back. The gate belongs on the transfer, not the edit."""
    from app.models.crm import Lead

    a, _ = sweep
    lead = db_session.query(Lead).filter(Lead.tenant_id == a.tenant.id).first()

    bare = {k: v for k, v in a.headers.items() if k.lower() != "x-confirm-password"}
    res = await client.patch(
        f"/v1/api/leads/{lead.id}", json={"name": "Renamed By Test"}, headers=bare
    )

    assert res.status_code == 200, (res.status_code, res.text)
