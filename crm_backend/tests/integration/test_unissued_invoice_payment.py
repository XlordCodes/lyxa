# tests/integration/test_unissued_invoice_payment.py
"""
Money against a document that was never issued.

A draft invoice has no serial and no tax document: it is a form somebody is
still filling in, not a bill. Recording a payment against one used to work, and
the status writer then flipped the draft straight to ``partial`` - which put a
never-issued invoice on the receivables board, in the dunning queue and in the
month's invoiced total, with a serial no customer ever saw.

The refusal is the rule. These tests are the class: every payment path that
takes an invoice id must refuse a draft, and a refused payment must leave no
trace of itself behind.

The API answers as the product's role, so these payment paths run under the row
level security policy rather than around it. Seeding stays on the owner
connection, because creating a workspace is cross-tenant work by nature. The
last test is the policy check: an ordinary app-role session with a tenant set
must not see another workspace's invoice.
"""

import uuid
from decimal import Decimal

import pytest
from sqlalchemy import text

from app.authentication.hashing import hash_password
from app.core.roles import ROLE_ADMIN, seed_workspace_roles
from app.models.auth import User
from app.models.crm import Contact
from app.models.finance import Invoice, LedgerEntry, Payment

from tests.integration.money_fixtures import issue_invoice_for_payment

pytestmark = pytest.mark.asyncio


def _workspace_user(owner_session, name: str = "Money Admin") -> User:
    from app.models.tenant import Tenant

    tenant = Tenant(name=f"Money {uuid.uuid4().hex[:6]}", currency="INR")
    owner_session.add(tenant)
    owner_session.commit()
    owner_session.refresh(tenant)

    roles = seed_workspace_roles(owner_session, tenant.id)
    user = User(
        email=f"money_{uuid.uuid4().hex[:8]}@example.com",
        hashed_password=hash_password("SecurePass123!"),
        name=name,
        tenant_id=tenant.id,
        role_id=roles[ROLE_ADMIN].id,
    )
    owner_session.add(user)
    owner_session.commit()
    owner_session.refresh(user)
    return user


def _draft_invoice(db, tenant_id: int, owner_id: int) -> Invoice:
    contact = Contact(
        tenant_id=tenant_id,
        name=f"Draft Co {uuid.uuid4().hex[:6]}",
        phone=f"+1555{uuid.uuid4().int % 10**7:07d}",
        owner_id=owner_id,
    )
    db.add(contact)
    db.commit()
    db.refresh(contact)

    invoice = Invoice(
        tenant_id=tenant_id,
        contact_id=contact.id,
        total_amount=Decimal("100.00"),
        status="draft",
    )
    db.add(invoice)
    db.commit()
    db.refresh(invoice)
    return invoice


async def test_a_payment_against_a_draft_is_refused_and_leaves_nothing_behind(
    app_role_client, headers_for
):
    client, owner_session = app_role_client
    user = _workspace_user(owner_session)
    invoice = _draft_invoice(owner_session, user.tenant_id, user.id)

    response = await client.post(
        "/v1/api/finance/payments",
        json={"invoice_id": invoice.id, "amount": "100.00", "method": "cash"},
        headers=headers_for(user),
    )

    assert response.status_code == 400, response.text
    assert "draft" in response.text.lower()

    owner_session.expire_all()
    assert (
        owner_session.query(Payment).filter(Payment.invoice_id == invoice.id).count() == 0
    )
    assert (
        owner_session.query(LedgerEntry)
        .filter(
            LedgerEntry.tenant_id == user.tenant_id,
            LedgerEntry.reference_entity == "Payment",
        )
        .count()
        == 0
    )
    assert owner_session.get(Invoice, invoice.id).status == "draft"


async def test_an_issued_invoice_still_takes_a_payment(app_role_client, headers_for):
    """The refusal is about the document's state, not about refusing payments."""
    client, owner_session = app_role_client
    user = _workspace_user(owner_session)
    draft = _draft_invoice(owner_session, user.tenant_id, user.id)
    invoice_id = await issue_invoice_for_payment(
        client,
        headers_for(user),
        owner_session,
        user.tenant_id,
        draft.contact_id,
        "100.00",
    )

    response = await client.post(
        "/v1/api/finance/payments",
        json={"invoice_id": invoice_id, "amount": "100.00", "method": "cash"},
        headers=headers_for(user),
    )

    assert response.status_code == 200, response.text
    assert response.json()["status"] == "paid"


async def test_the_policy_hides_another_workspaces_invoice(app_role_client, headers_for):
    """The policy itself, not the payment route's own scoping.

    The two tests above prove the payment path is scoped by workspace. This one
    asks the database directly: an ordinary app-role session with a tenant set
    must see its own invoice and not another workspace's. Without it this file
    would look like policy coverage and only be app-scoping coverage.
    """
    from tests.conftest import app_role_sessionmaker

    _, owner_session = app_role_client
    mine = _workspace_user(owner_session)
    theirs = _workspace_user(owner_session)
    my_invoice = _draft_invoice(owner_session, mine.tenant_id, mine.id)
    their_invoice = _draft_invoice(owner_session, theirs.tenant_id, theirs.id)

    engine, Session = app_role_sessionmaker()
    try:
        with Session() as db:
            db.execute(
                text("SELECT set_config('app.current_tenant', :tenant, true)"),
                {"tenant": str(mine.tenant_id)},
            )
            seen = db.execute(
                text("SELECT count(*) FROM invoices WHERE id = :id"),
                {"id": my_invoice.id},
            ).scalar()
            hidden = db.execute(
                text("SELECT count(*) FROM invoices WHERE id = :id"),
                {"id": their_invoice.id},
            ).scalar()
    finally:
        engine.dispose()

    assert seen == 1, "the app role cannot see this workspace's own invoice"
    assert hidden == 0, (
        "the app role read another workspace's invoice with its own tenant set: "
        f"{hidden}. Row level security is not enforcing the policy."
    )
