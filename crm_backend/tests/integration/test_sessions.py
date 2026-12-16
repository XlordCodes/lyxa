# tests/integration/test_sessions.py
"""
Signed-in devices: listed, endable, and ended for real.

The failure this is written against is a settings screen that shows a list and a
Sign out button that changes nothing: the token keeps working because nothing on
the request path ever looked at the row.
"""

import pytest
from httpx import AsyncClient

from app.models.session import UserSession

pytestmark = pytest.mark.asyncio


async def _sign_in(client, email: str, password: str, user_agent: str = "pytest/1.0") -> str:
    res = await client.post(
        "/v1/api/auth/token",
        data={"username": email, "password": password, "grant_type": "password"},
        headers={"user-agent": user_agent},
    )
    assert res.status_code == 200, res.text
    return res.json()["access_token"]


def _headers(token: str) -> dict:
    return {"Authorization": f"Bearer {token}"}


async def test_signing_in_records_the_device_it_came_from(
    client: AsyncClient, db_session, make_workspace_user
):
    me = make_workspace_user()
    token = await _sign_in(client, me.email, "SecurePass123!", user_agent="Phone/Android")

    db_session.expire_all()
    rows = db_session.query(UserSession).filter(UserSession.user_id == me.id).all()
    assert len(rows) == 1
    assert rows[0].user_agent == "Phone/Android"
    assert rows[0].revoked_at is None

    res = await client.get("/v1/api/auth/sessions", headers=_headers(token))
    assert res.status_code == 200, res.text
    body = res.json()
    assert len(body) == 1
    assert body[0]["current"] is True, "the session in use has to say so"


async def test_two_devices_are_two_sessions_and_one_can_be_ended(
    client: AsyncClient, db_session, make_workspace_user
):
    me = make_workspace_user()
    laptop = await _sign_in(client, me.email, "SecurePass123!", user_agent="Laptop")
    phone = await _sign_in(client, me.email, "SecurePass123!", user_agent="Phone")

    listed = (await client.get("/v1/api/auth/sessions", headers=_headers(laptop))).json()
    assert len(listed) == 2
    phone_row = next(row for row in listed if row["user_agent"] == "Phone")

    ended = await client.delete(f"/v1/api/auth/sessions/{phone_row['id']}", headers=_headers(laptop))
    assert ended.status_code == 200

    # The phone's token stops working on its next request, which is the whole point.
    refused = await client.get("/v1/api/auth/users/me", headers=_headers(phone))
    assert refused.status_code == 401, refused.text
    assert "signed out" in refused.text

    # And the laptop is untouched.
    still = await client.get("/v1/api/auth/users/me", headers=_headers(laptop))
    assert still.status_code == 200


async def test_signing_out_everywhere_keeps_the_session_asking(
    client: AsyncClient, db_session, make_workspace_user
):
    me = make_workspace_user()
    laptop = await _sign_in(client, me.email, "SecurePass123!", user_agent="Laptop")
    phone = await _sign_in(client, me.email, "SecurePass123!", user_agent="Phone")
    tablet = await _sign_in(client, me.email, "SecurePass123!", user_agent="Tablet")

    res = await client.post("/v1/api/auth/sessions/end-others", headers=_headers(laptop))
    assert res.status_code == 200
    assert res.json()["ended"] == 2

    assert (await client.get("/v1/api/auth/users/me", headers=_headers(phone))).status_code == 401
    assert (await client.get("/v1/api/auth/users/me", headers=_headers(tablet))).status_code == 401
    assert (await client.get("/v1/api/auth/users/me", headers=_headers(laptop))).status_code == 200


async def test_another_persons_session_is_a_miss_not_a_refusal(
    client: AsyncClient, db_session, make_workspace_user
):
    me = make_workspace_user()
    other = make_workspace_user()
    my_token = await _sign_in(client, me.email, "SecurePass123!")
    other_token = await _sign_in(client, other.email, "SecurePass123!")

    other_rows = (await client.get("/v1/api/auth/sessions", headers=_headers(other_token))).json()
    res = await client.delete(
        f"/v1/api/auth/sessions/{other_rows[0]['id']}", headers=_headers(my_token)
    )

    assert res.status_code == 404, "the answer must not confirm somebody else's row exists"
    # Their session is still open.
    assert (await client.get("/v1/api/auth/users/me", headers=_headers(other_token))).status_code == 200


async def test_an_expired_session_row_stops_working(
    client: AsyncClient, db_session, make_workspace_user
):
    from datetime import datetime, timedelta, timezone

    me = make_workspace_user()
    token = await _sign_in(client, me.email, "SecurePass123!")

    db_session.expire_all()
    row = db_session.query(UserSession).filter(UserSession.user_id == me.id).one()
    row.expires_at = datetime.now(timezone.utc) - timedelta(minutes=1)
    db_session.commit()

    res = await client.get("/v1/api/auth/users/me", headers=_headers(token))
    assert res.status_code == 401
