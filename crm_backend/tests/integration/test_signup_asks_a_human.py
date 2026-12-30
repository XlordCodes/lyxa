# tests/integration/test_signup_asks_a_human.py
"""
Signup asks for a human before it makes a workspace.

Signup is the only route that creates a workspace from nothing and needs no
session to reach it, so it is the one route a script can call without limit. It
had nothing in front of it: a loop could make workspaces as fast as the database
would take them.

Two things these tests insist on. A refusal leaves nothing behind - no user, no
workspace, no receipt - because a half-created account is worse than a refused
one. And a challenge is worth one attempt: a wrong answer burns it, so guessing
costs a new question every time.
"""

import uuid

import pytest

from app import models
from app.services import captcha

pytestmark = pytest.mark.asyncio

SIGNUP = "/v1/api/auth/register"


def _payload(**extra):
    return {
        "email": f"signup_{uuid.uuid4().hex[:8]}@example.com",
        "password": "SecurePass123!",
        "name": "Signup Tester",
        **extra,
    }


def _users_with(db, email: str) -> int:
    return db.query(models.User).filter(models.User.email == email).count()


def _workspaces(db) -> int:
    return db.query(models.Tenant).count()


async def test_a_signup_with_no_captcha_is_refused_and_leaves_nothing(client, db_session):
    # Driven through the transport, so the test client's habit of answering the
    # challenge for other tests does not apply: this is what a script sends.
    body = _payload()
    before = _workspaces(db_session)

    res = await client.request("POST", SIGNUP, json=body)

    assert res.status_code in (400, 422), res.text
    assert _users_with(db_session, body["email"]) == 0
    assert _workspaces(db_session) == before


async def test_a_wrong_answer_is_refused_and_leaves_nothing(client, db_session):
    challenge = (await client.get("/v1/api/auth/captcha")).json()
    body = _payload(captcha_id=challenge["id"], captcha_answer="999")
    before = _workspaces(db_session)

    res = await client.post(SIGNUP, json=body)

    assert res.status_code == 400, res.text
    assert "answer" in res.json()["detail"].lower()
    assert _users_with(db_session, body["email"]) == 0
    assert _workspaces(db_session) == before


async def test_the_challenge_is_worth_one_attempt(client, db_session):
    """A wrong answer burns the question, so guessing costs a new one each time."""
    challenge = (await client.get("/v1/api/auth/captcha")).json()
    numbers = [int(part) for part in challenge["question"].replace("?", " ").split() if part.isdigit()]
    right = str(sum(numbers))

    wrong = await client.post(
        SIGNUP, json=_payload(captcha_id=challenge["id"], captcha_answer="12345")
    )
    assert wrong.status_code == 400, wrong.text

    # The same challenge, now answered correctly, is still refused: it is spent.
    body = _payload(captcha_id=challenge["id"], captcha_answer=right)
    replay = await client.post(SIGNUP, json=body)
    assert replay.status_code == 400, replay.text
    assert _users_with(db_session, body["email"]) == 0


async def test_a_right_answer_creates_the_workspace(client, db_session):
    challenge = (await client.get("/v1/api/auth/captcha")).json()
    numbers = [int(part) for part in challenge["question"].replace("?", " ").split() if part.isdigit()]
    body = _payload(captcha_id=challenge["id"], captcha_answer=str(sum(numbers)))

    res = await client.post(SIGNUP, json=body)

    assert res.status_code == 201, res.text
    assert res.json()["email"] == body["email"]
    assert _users_with(db_session, body["email"]) == 1


async def test_an_unknown_challenge_is_refused(client, db_session):
    body = _payload(captcha_id="not-a-challenge-this-server-issued", captcha_answer="4")
    before = _workspaces(db_session)

    res = await client.post(SIGNUP, json=body)

    assert res.status_code == 400, res.text
    assert _users_with(db_session, body["email"]) == 0
    assert _workspaces(db_session) == before


async def test_a_store_that_cannot_be_reached_refuses_rather_than_allows(
    client, db_session, monkeypatch
):
    """
    The opposite choice to the AI quota, on purpose.

    A cache blip must not take the assistant offline, so that limiter allows. Here
    the thing being protected is the route itself, so an unverifiable signup is
    refused with a sentence a person can act on, and still nothing is written.
    """

    class Broken:
        def set(self, *args, **kwargs):
            raise RuntimeError("redis is down")

        def get(self, *args, **kwargs):
            raise RuntimeError("redis is down")

        def delete(self, *args, **kwargs):
            raise RuntimeError("redis is down")

    monkeypatch.setattr(captcha, "_sync_client", Broken())
    body = _payload(captcha_id="anything", captcha_answer="4")
    before = _workspaces(db_session)

    res = await client.post(SIGNUP, json=body)

    assert res.status_code == 503, res.text
    assert _users_with(db_session, body["email"]) == 0
    assert _workspaces(db_session) == before
