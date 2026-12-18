# tests/integration/test_password_reset.py
"""
The way back into an account, and the ways it must not become a way in.

The flow is standard, so what these tests pin down is the parts a standard flow
gets wrong: the answer that must not depend on whether the account exists, the
token that must be single use and short lived, the session that must die with
the old password, and the database row that must not contain a working link.

The email sender is stubbed at the service boundary: the point is the token that
reaches it and the row that is written, not Resend's own behaviour.
"""

import uuid
from datetime import datetime, timedelta, timezone

import pytest
from httpx import AsyncClient

from app.core.config import settings
from app.models.auth import User
from app.models.password_reset import PasswordReset
from app.services import password_reset

pytestmark = pytest.mark.asyncio


@pytest.fixture
def sent(monkeypatch):
    """
    Capture what the reset route asks the emailer to send.

    Patched at the class the route constructs, so the route's own code - the
    token, the link, the template context - runs for real.
    """
    sent: list[dict] = []

    def _send(self, **kwargs):
        sent.append(kwargs)
        return {"id": "stub"}

    monkeypatch.setattr("app.services.email_service.Emailer.send_mail", _send)
    return sent


def _link_token(message: dict) -> str:
    url = message["context"]["reset_url"]
    return url.split("token=", 1)[1]


async def test_a_reset_sets_a_new_password_and_ends_the_old_session(
    client: AsyncClient, make_workspace_user, headers_for, sent
):
    """
    The whole flow, once: ask, receive the link, set the password, and find that
    the session opened under the old password is gone.
    """
    user = make_workspace_user(name="Owner")
    old_token = headers_for(user)
    assert (await client.get("/v1/api/auth/users/me", headers=old_token)).status_code == 200

    asked = await client.post(
        "/v1/api/auth/password-reset/request", json={"email": user.email}
    )
    assert asked.status_code == 202, asked.text
    assert len(sent) == 1, "one email for one request"
    assert sent[0]["to_email"] == user.email
    token = _link_token(sent[0])

    done = await client.post(
        "/v1/api/auth/password-reset/confirm",
        json={"token": token, "new_password": "BrandNewPass123!"},
    )
    assert done.status_code == 204, done.text

    # The old session is dead, because the token version moved.
    assert (await client.get("/v1/api/auth/users/me", headers=old_token)).status_code == 401

    # The new password works, the old one does not.
    good = await client.post(
        "/v1/api/auth/token",
        data={"username": user.email, "password": "BrandNewPass123!"},
    )
    assert good.status_code == 200, good.text
    bad = await client.post(
        "/v1/api/auth/token",
        data={"username": user.email, "password": "SecurePass123!"},
    )
    assert bad.status_code == 401


async def test_an_unknown_address_gets_the_same_answer_and_no_email(
    client: AsyncClient, make_workspace_user, sent
):
    """
    The form must not be an account-enumeration oracle.

    Same status, same body, and nothing sent - because a different answer here
    is a way to ask "does this person use this product?" one address at a time.
    """
    user = make_workspace_user(name="Owner")

    known = await client.post("/v1/api/auth/password-reset/request", json={"email": user.email})
    unknown = await client.post(
        "/v1/api/auth/password-reset/request", json={"email": f"nobody_{uuid.uuid4().hex[:6]}@example.com"}
    )

    assert known.status_code == unknown.status_code == 202
    assert known.json() == unknown.json()
    assert len(sent) == 1, "only the real account gets an email"


async def test_the_token_is_stored_only_as_a_hash(
    client: AsyncClient, db_session, make_workspace_user, sent
):
    """
    A database read must not hand somebody a working reset link.
    """
    user = make_workspace_user(name="Owner")
    await client.post("/v1/api/auth/password-reset/request", json={"email": user.email})
    token = _link_token(sent[0])

    row = db_session.query(PasswordReset).filter(PasswordReset.user_id == user.id).one()
    assert row.token_hash == password_reset.hash_token(token)
    assert token not in row.token_hash
    assert len(row.token_hash) == 64


async def test_a_link_works_once(
    client: AsyncClient, make_workspace_user, sent
):
    user = make_workspace_user(name="Owner")
    await client.post("/v1/api/auth/password-reset/request", json={"email": user.email})
    token = _link_token(sent[0])

    first = await client.post(
        "/v1/api/auth/password-reset/confirm",
        json={"token": token, "new_password": "FirstNewPass123!"},
    )
    assert first.status_code == 204

    second = await client.post(
        "/v1/api/auth/password-reset/confirm",
        json={"token": token, "new_password": "SecondNewPass123!"},
    )
    assert second.status_code == 400, "a used link has to be refused"

    # And the first password is the one that works: the replay changed nothing.
    ok = await client.post(
        "/v1/api/auth/token",
        data={"username": user.email, "password": "FirstNewPass123!"},
    )
    assert ok.status_code == 200


async def test_an_expired_link_is_refused(
    client: AsyncClient, db_session, make_workspace_user, sent
):
    user = make_workspace_user(name="Owner")
    await client.post("/v1/api/auth/password-reset/request", json={"email": user.email})
    token = _link_token(sent[0])

    row = db_session.query(PasswordReset).filter(PasswordReset.user_id == user.id).one()
    row.expires_at = datetime.now(timezone.utc) - timedelta(minutes=1)
    db_session.commit()

    res = await client.post(
        "/v1/api/auth/password-reset/confirm",
        json={"token": token, "new_password": "TooLatePass123!"},
    )
    assert res.status_code == 400
    assert "no longer usable" in res.json()["detail"]


async def test_a_made_up_token_is_refused_the_same_way(
    client: AsyncClient, make_workspace_user
):
    """An invented token and an expired one say the same thing, so neither is a probe."""
    res = await client.post(
        "/v1/api/auth/password-reset/confirm",
        json={"token": "x" * 43, "new_password": "MadeUpPass123!"},
    )
    assert res.status_code == 400
    assert "no longer usable" in res.json()["detail"]


async def test_asking_twice_leaves_only_the_newest_link_working(
    client: AsyncClient, make_workspace_user, sent
):
    """
    A person who asks twice gets two emails; only the second link works.

    Otherwise an older link - one that may have been forwarded or copied - stays
    live after the person has already done the sensible thing and asked again.
    """
    user = make_workspace_user(name="Owner")
    await client.post("/v1/api/auth/password-reset/request", json={"email": user.email})
    first_token = _link_token(sent[0])
    await client.post("/v1/api/auth/password-reset/request", json={"email": user.email})
    second_token = _link_token(sent[1])

    stale = await client.post(
        "/v1/api/auth/password-reset/confirm",
        json={"token": first_token, "new_password": "StalePass1234!"},
    )
    assert stale.status_code == 400

    fresh = await client.post(
        "/v1/api/auth/password-reset/confirm",
        json={"token": second_token, "new_password": "FreshPass1234!"},
    )
    assert fresh.status_code == 204


async def test_the_reset_is_written_to_the_workspace_trail(
    committing_client, fresh_session, sent
):
    """
    A password change is a security event, and the workspace's own trail is where
    its owner looks for one.

    Read through a second connection: a trail row that is not committed is not a
    trail. Through the shared transaction this assertion passed with the commit
    deleted from the reset service, because it was reading the app's own
    uncommitted work.
    """
    from sqlalchemy import text

    from app.core.roles import ROLE_ADMIN, seed_workspace_roles
    from app.models.tenant import Tenant

    client, session = committing_client
    tenant = Tenant(name=f"Reset {uuid.uuid4().hex[:6]}")
    session.add(tenant)
    session.commit()
    session.refresh(tenant)
    roles = seed_workspace_roles(session, tenant.id)
    user = User(
        email=f"reset_{uuid.uuid4().hex[:8]}@example.com",
        hashed_password="x",
        name="Owner",
        tenant_id=tenant.id,
        role_id=roles[ROLE_ADMIN].id,
    )
    session.add(user)
    session.commit()
    session.refresh(user)

    requested = await client.post("/v1/api/auth/password-reset/request", json={"email": user.email})
    assert requested.status_code in (200, 202, 204), requested.text
    token = _link_token(sent[0])
    confirmed = await client.post(
        "/v1/api/auth/password-reset/confirm",
        json={"token": token, "new_password": "TrailPass1234!"},
    )
    assert confirmed.status_code == 204, confirmed.text

    reader = fresh_session()
    rows = reader.execute(
        text(
            "SELECT entity_id, changes FROM audit_logs WHERE tenant_id = :tenant "
            "AND entity = 'User' ORDER BY id"
        ),
        {"tenant": tenant.id},
    ).mappings().all()
    assert rows, "the reset left no committed User row in the trail"
    row = rows[-1]
    assert row["entity_id"] == user.id
    assert row["changes"]["password"]["new"].startswith("reset")


async def test_a_weak_password_is_refused_before_the_token_is_used(
    client: AsyncClient, db_session, make_workspace_user, sent
):
    """The same complexity rule as registration, and a rejected password does not burn the link."""
    user = make_workspace_user(name="Owner")
    await client.post("/v1/api/auth/password-reset/request", json={"email": user.email})
    token = _link_token(sent[0])

    weak = await client.post(
        "/v1/api/auth/password-reset/confirm",
        json={"token": token, "new_password": "short"},
    )
    assert weak.status_code == 422, weak.text

    row = db_session.query(PasswordReset).filter(PasswordReset.user_id == user.id).one()
    assert row.used_at is None, "a rejected password must not spend the link"


async def test_one_caller_asking_over_and_over_is_refused(
    client: AsyncClient, make_workspace_user, sent, monkeypatch
):
    """
    The public form sends mail on demand, so one caller cannot loop it.

    The count happens before the account is looked up, so an address that does
    not exist spends the same budget as a real one and the refusal cannot be
    used to tell the two apart.
    """
    monkeypatch.setattr(settings, "PUBLIC_HOURLY_QUOTA", 2)
    user = make_workspace_user(name="Owner")

    answers = []
    for _ in range(3):
        answers.append(
            await client.post(
                "/v1/api/auth/password-reset/request", json={"email": user.email}
            )
        )

    assert [a.status_code for a in answers] == [202, 202, 429]
    assert len(sent) == 2, "the refused request must not send a third email"
    assert answers[-1].headers["Retry-After"] == "3600"


async def test_guessing_a_reset_token_is_rate_limited_before_it_is_answered(
    client: AsyncClient, monkeypatch
):
    """
    A guessed token is bounded by the request ceiling, not by luck.

    The token itself is 256 bits and stored as a hash, so guessing it is not a
    realistic attack; what matters is that the endpoint cannot be used as an
    oracle at unlimited speed. This drives one address past the ceiling and
    expects the limiter to answer, not the token check.
    """
    from app.core.config import settings

    monkeypatch.setattr(settings, "PUBLIC_HOURLY_QUOTA", 3)

    answers = []
    for _ in range(4):
        res = await client.post(
            "/v1/api/auth/password-reset/confirm",
            json={"token": "x" * 43, "new_password": "Another-Passw0rd!"},
        )
        answers.append(res.status_code)

    assert answers[:3] == [400, 400, 400], answers
    assert answers[3] == 429, (
        f"the fourth guess answered {answers[3]}; the ceiling should answer first"
    )


async def test_guessing_a_reset_link_is_cut_off(
    client: AsyncClient, monkeypatch
):
    """
    Guesses run out faster than the mail quota does.

    The request route's hourly quota already answers on this route, but it is
    the quota for causing mail. A caller doing nothing but guessing is spending
    a different thing, and gets its own smaller ceiling.
    """
    monkeypatch.setattr(settings, "RESET_ATTEMPT_QUOTA", 3)

    answers = []
    for _ in range(4):
        answers.append(
            await client.post(
                "/v1/api/auth/password-reset/confirm",
                json={"token": "x" * 43, "new_password": "Another-Passw0rd!"},
            )
        )

    assert [a.status_code for a in answers] == [400, 400, 400, 429]
    assert answers[-1].headers["Retry-After"] == "3600"


async def test_a_link_works_after_a_couple_of_wrong_guesses(
    client: AsyncClient, make_workspace_user, sent, monkeypatch
):
    """
    Mistyping twice must not cost a person their link.

    A successful use clears what this caller spent, so the next wrong guess
    starts again at one instead of arriving already refused.
    """
    monkeypatch.setattr(settings, "RESET_ATTEMPT_QUOTA", 3)
    user = make_workspace_user(name="Owner")
    await client.post("/v1/api/auth/password-reset/request", json={"email": user.email})
    token = _link_token(sent[0])

    wrong = {"token": "y" * 43, "new_password": "Another-Passw0rd!"}
    assert (await client.post("/v1/api/auth/password-reset/confirm", json=wrong)).status_code == 400
    assert (await client.post("/v1/api/auth/password-reset/confirm", json=wrong)).status_code == 400

    good = await client.post(
        "/v1/api/auth/password-reset/confirm",
        json={"token": token, "new_password": "Another-Passw0rd!"},
    )
    assert good.status_code == 204

    again = await client.post("/v1/api/auth/password-reset/confirm", json=wrong)
    assert again.status_code == 400, "a used link clears the count for this caller"


async def test_a_request_the_limiter_cannot_count_is_allowed_and_says_so(
    client, db_session, monkeypatch
):
    """
    The request counter is spam control: it fails open, loudly.

    Refusing every password reset because the cache blipped would lock a
    workspace out at the moment it most needs in. Failing open in silence is the
    part that is not allowed, so the number shows on the ops surface.
    """
    from app.services import public_rate_limit

    async def no_store(*args, **kwargs):
        return None

    monkeypatch.setattr(public_rate_limit, "increment_counter", no_store)

    res = await client.post(
        "/v1/api/auth/password-reset/request",
        json={"email": "nobody-here@example.com"},
        headers={"X-Forwarded-For": "203.0.113.9"},
    )
    assert res.status_code == 202, res.text

    report = (await client.get("/ops/limits")).json()["rate_limit"]
    assert report["events"] >= 1
    assert report["last"] is not None


async def test_a_reset_link_cannot_be_guessed_when_the_limiter_cannot_count(
    client, db_session, monkeypatch
):
    """
    The attempt counter is a secret's guard: it fails closed.

    With the counter gone the endpoint cannot tell how many guesses are left, so
    it must not let one through - a limiter that evaporates with the cache is
    not a limiter.
    """
    from app.services import public_rate_limit

    async def no_store(*args, **kwargs):
        return None

    monkeypatch.setattr(public_rate_limit, "increment_counter", no_store)

    res = await client.post(
        "/v1/api/auth/password-reset/confirm",
        json={"token": "not-a-real-token-but-long-enough-0123456789", "new_password": "Str0ng!Passw0rd9"},
        headers={"X-Forwarded-For": "203.0.113.10"},
    )
    assert res.status_code == 503, res.text
    assert "cannot check how many attempts" in res.json()["detail"]
