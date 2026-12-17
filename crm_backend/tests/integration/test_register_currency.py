# tests/integration/test_register_currency.py
"""
The currency a signup asks for is the currency the workspace keeps.

Signup ignored a currency in its own body, and the workspace defaulted to USD.
Issuing an invoice is rupees only, so a person who had just signed up with INR
in the form found the first invoice refused with a sentence telling them to
change the currency first - a setting they had already filled in.

Two things are pinned here: the body is honoured, and a signup that says nothing
gets rupees rather than dollars.
"""

import uuid

import pytest
from httpx import AsyncClient
from sqlalchemy.orm import Session

from app.models.auth import User
from app.models.tenant import Tenant

pytestmark = pytest.mark.asyncio


async def _signup(client: AsyncClient, db: Session, **extra) -> Tenant:
    email = f"signup_{uuid.uuid4().hex[:8]}@example.com"
    response = await client.post(
        "/v1/api/auth/register",
        json={
            "email": email,
            "password": "SecurePass123!",
            "name": "New Owner",
            **extra,
        },
    )
    assert response.status_code in (200, 201), response.text
    db.expire_all()
    user = db.query(User).filter(User.email == email).one()
    return db.get(Tenant, user.tenant_id)


async def test_a_signup_that_asks_for_rupees_gets_rupees(client: AsyncClient, db_session: Session):
    tenant = await _signup(client, db_session, currency="INR")
    assert tenant.currency == "INR"


async def test_a_signup_that_asks_for_another_currency_gets_it(
    client: AsyncClient, db_session: Session
):
    """The default is rupees, not a rule: a workspace may keep dollars."""
    tenant = await _signup(client, db_session, currency="usd")
    assert tenant.currency == "USD"


async def test_a_signup_that_says_nothing_gets_rupees(client: AsyncClient, db_session: Session):
    """
    Dollars used to be the default, which meant a brand new workspace could not
    issue an invoice until somebody found the setting.
    """
    tenant = await _signup(client, db_session)
    assert tenant.currency == "INR"


async def test_a_currency_that_is_not_three_letters_is_refused(
    client: AsyncClient, db_session: Session
):
    email = f"signup_{uuid.uuid4().hex[:8]}@example.com"
    response = await client.post(
        "/v1/api/auth/register",
        json={
            "email": email,
            "password": "SecurePass123!",
            "name": "New Owner",
            "currency": "rupees",
        },
    )
    assert response.status_code == 422, response.text
    db_session.expire_all()
    assert db_session.query(User).filter(User.email == email).first() is None


async def test_the_register_response_says_which_currency_the_workspace_keeps(
    client: AsyncClient, db_session: Session
):
    """
    The response carries the workspace currency, the same way /auth/users/me
    does. It reported null while the workspace was on INR, so a client reading
    the field decided there was no currency and fell back to dollars.
    """
    email = f"signup_{uuid.uuid4().hex[:8]}@example.com"
    response = await client.post(
        "/v1/api/auth/register",
        json={"email": email, "password": "SecurePass123!", "name": "New Owner"},
    )
    assert response.status_code in (200, 201), response.text
    assert response.json()["workspace_currency"] == "INR"
