# tests/integration/test_contact_delete_keeps_the_work.py
#
# The API answers as the product's role here: client, db_session, test_user and
# auth_headers are shadowed below with app-role versions, so the delete runs under
# the row level security policy rather than around it. Seeding stays on the owner
# connection, because creating a workspace is cross-tenant work by nature. The
# last test asks the database directly, which the API assertions cannot do for it.
"""
Deleting a customer does not delete the work or the evidence.

Two foreign keys to contacts used to cascade, so removing a customer took their
tasks and their consent history with them:

- a task about a customer is work somebody still has to do, and it does not stop
  mattering because the customer record was removed;
- a consent event is the evidence that we were allowed to message somebody, and
  the model's own docstring says the app never deletes them. The database was
  deleting them behind the app's back.

What this pins: the task and the consent events survive with their contact
unlinked, the quote survives unlinked, and a customer with a live invoice
schedule is refused rather than having the billing stopped quietly.
"""

import uuid
from datetime import date
from decimal import Decimal

import pytest
from httpx import AsyncClient
from sqlalchemy.orm import Session

from app.models.consent import ConsentEvent
from app.models.crm import Contact
from app.models.quote import Quote
from app.models.recurring import InvoiceSchedule
from app.models.task import Task

pytestmark = pytest.mark.asyncio


def _customer(db: Session, tenant_id: int, owner_id: int) -> Contact:
    contact = Contact(
        tenant_id=tenant_id,
        name="Customer To Remove",
        phone=f"+1555{uuid.uuid4().int % 10**7:07d}",
        owner_id=owner_id,
    )
    db.add(contact)
    db.commit()
    db.refresh(contact)
    return contact




# ---------------------------------------------------------------------------
# The app role, for this file only.
# ---------------------------------------------------------------------------


def _seeded_workspace(owner_session):
    import uuid

    from app.authentication.hashing import hash_password
    from app.core.roles import ROLE_ADMIN, seed_workspace_roles
    from app.models.auth import User
    from app.models.tenant import Tenant

    tenant = Tenant(name=f"Delete {uuid.uuid4().hex[:6]}", currency="INR")
    owner_session.add(tenant)
    owner_session.commit()
    owner_session.refresh(tenant)
    roles = seed_workspace_roles(owner_session, tenant.id)
    user = User(
        email=f"delete_{uuid.uuid4().hex[:8]}@example.com",
        hashed_password=hash_password("SecurePass123!"),
        name="Delete Admin",
        tenant_id=tenant.id,
        role_id=roles[ROLE_ADMIN].id,
    )
    owner_session.add(user)
    owner_session.commit()
    owner_session.refresh(user)
    return tenant, user


@pytest.fixture
def workspace(app_role_client, mock_celery_tasks):
    client, owner_session = app_role_client
    tenant, user = _seeded_workspace(owner_session)
    return client, owner_session, tenant, user


@pytest.fixture
def client(workspace):
    return workspace[0]


@pytest.fixture
def db_session(workspace):
    return workspace[1]


@pytest.fixture
def test_user(workspace):
    return workspace[3]


async def test_removing_a_customer_keeps_the_task_the_quote_and_the_consent(
    client: AsyncClient, auth_headers: dict, test_user, db_session: Session
):
    contact = _customer(db_session, test_user.tenant_id, test_user.id)
    contact_id = contact.id

    task = Task(
        tenant_id=test_user.tenant_id,
        title="Call about the delivery",
        owner_id=test_user.id,
        contact_id=contact.id,
    )
    quote = Quote(
        tenant_id=test_user.tenant_id,
        contact_id=contact.id,
        number=f"Q/T/{uuid.uuid4().hex[:6]}",
        status="draft",
        subtotal=Decimal("100.00"),
        total_amount=Decimal("100.00"),
    )
    consent = ConsentEvent(
        tenant_id=test_user.tenant_id,
        contact_id=contact.id,
        channel="whatsapp",
        purpose="service",
        action="granted",
    )
    db_session.add_all([task, quote, consent])
    db_session.commit()
    for row in (task, quote, consent):
        db_session.refresh(row)

    response = await client.delete(
        f"/v1/api/contacts/{contact.id}",
        headers={**auth_headers, "X-Confirm-Password": "SecurePass123!"},
    )
    assert response.status_code in (200, 204), response.text

    # The app deleted the row on its own connection, so this session's identity
    # map still holds the object and reading anything off it now raises rather
    # than answering. Drop the identity map and ask a fresh SELECT instead.
    db_session.expunge_all()
    assert db_session.query(Contact).filter(Contact.id == contact_id).count() == 0

    surviving_task = db_session.get(Task, task.id)
    assert surviving_task is not None, "deleting a customer deleted their task"
    assert surviving_task.contact_id is None
    assert surviving_task.title == "Call about the delivery"

    surviving_quote = db_session.get(Quote, quote.id)
    assert surviving_quote is not None
    assert surviving_quote.contact_id is None

    surviving_consent = db_session.get(ConsentEvent, consent.id)
    assert surviving_consent is not None, "deleting a customer deleted the consent history"
    assert surviving_consent.contact_id is None
    assert surviving_consent.action == "granted"


async def test_a_customer_with_a_live_invoice_schedule_is_refused(
    client: AsyncClient, auth_headers: dict, test_user, db_session: Session
):
    """A standing instruction to bill them is a decision, not a cascade."""
    contact = _customer(db_session, test_user.tenant_id, test_user.id)
    db_session.add(
        InvoiceSchedule(
            tenant_id=test_user.tenant_id,
            name="Monthly retainer",
            contact_id=contact.id,
            frequency="monthly",
            interval_count=1,
            start_on=date.today(),
            next_run_on=date.today(),
            status="active",
        )
    )
    db_session.commit()

    response = await client.delete(
        f"/v1/api/contacts/{contact.id}",
        headers={**auth_headers, "X-Confirm-Password": "SecurePass123!"},
    )

    assert response.status_code == 409, response.text
    assert "schedule" in response.text.lower()

    db_session.expire_all()
    assert db_session.get(Contact, contact.id) is not None, "a refused delete removed the customer anyway"


async def test_the_policy_hides_another_workspaces_customer(workspace):
    """The policy, not the delete route's own scoping.

    The tests above prove the delete is confined to the caller's workspace. This
    asks the database: an ordinary app-role session with a tenant set sees its own
    contact and not another workspace's.
    """
    from sqlalchemy import text

    from tests.conftest import app_role_sessionmaker

    _, owner_session, mine, my_user = workspace
    other_tenant, other_user = _seeded_workspace(owner_session)
    my_contact = _customer(owner_session, mine.id, my_user.id)
    their_contact = _customer(owner_session, other_tenant.id, other_user.id)

    engine, Session = app_role_sessionmaker()
    try:
        with Session() as db:
            db.execute(
                text("SELECT set_config('app.current_tenant', :tenant, true)"),
                {"tenant": str(mine.id)},
            )
            seen = db.execute(
                text("SELECT count(*) FROM contacts WHERE id = :id"), {"id": my_contact.id}
            ).scalar()
            hidden = db.execute(
                text("SELECT count(*) FROM contacts WHERE id = :id"), {"id": their_contact.id}
            ).scalar()
    finally:
        engine.dispose()

    assert seen == 1, "the app role cannot see this workspace's own contact"
    assert hidden == 0, (
        "the app role read another workspace's contact with its own tenant set: "
        f"{hidden}. Row level security is not enforcing the policy."
    )
