# tests/integration/test_discard_draft_invoice.py
"""
Throwing away a draft that was never issued.

Before this route there was no way to remove a draft at all: DELETE was 405 and
void refused it, so a draft made by mistake - a duplicate, a wrong customer, a
typo in the amount - sat in the register forever and could not even be cancelled.

The line the product draws:

- a draft has no serial, no tax document and cannot take a payment, so it is not
  a record of anything. It can be thrown away, once, by the person who made it,
  and the screen says it cannot be recovered;
- an issued invoice is a financial record. It is never deleted. Voiding is its
  only exit, and the void refusal now says which of the two you are holding.

What this pins: a draft is discarded, an issued invoice is not, the password is
required, a draft carrying somebody else's document or somebody's money is
refused, and discarding a draft moves no customer, no report figure and no total.

The HTTP tests serve the API as the product's role, so the discard runs under the
row level security policy rather than around it, and the last test asks the
database directly whether another workspace's invoice is visible to an ordinary
app-role session. The service-level tests further down call FinanceService
directly - they are about the service's refusals, not about the API - so they
stay on the shared session and are not counted as policy coverage.
"""

from datetime import datetime, timezone
from decimal import Decimal

import pytest
from httpx import AsyncClient
from sqlalchemy.orm import Session

from app.authentication.hashing import hash_password
from app.core.roles import ROLE_ADMIN, seed_workspace_roles
from app.models.auth import User
from app.models.crm import Contact
from app.models.finance import Invoice
from app.reports.service_report import SalesSummaryService
from app.services import gst_summary, invoice_issue
from app.services.finance_service import FinanceService
from app.services.invoice_issue import IssueLine

pytestmark = pytest.mark.asyncio

MOMENT = datetime(2026, 12, 13, 10, 0, tzinfo=timezone.utc)


def _workspace(db: Session, user):
    from app.models.tenant import Tenant

    tenant = db.query(Tenant).filter(Tenant.id == user.tenant_id).one()
    tenant.legal_name = "Northstar Trading"
    tenant.gstin = "33AABCN1234M1Z5"
    tenant.state_code = "33"
    tenant.address_line1 = "12 Mount Road"
    tenant.city = "Chennai"
    tenant.currency = "INR"
    db.commit()
    db.refresh(tenant)
    return tenant


def _contact(db: Session, user, name: str = "Ananya Rao") -> Contact:
    contact = Contact(
        tenant_id=user.tenant_id,
        name=name,
        owner_id=user.id,
        billing_state_code="29",
    )
    db.add(contact)
    db.commit()
    db.refresh(contact)
    return contact


def _draft(db: Session, user, contact: Contact, total: str = "1000.00") -> Invoice:
    invoice = Invoice(
        tenant_id=user.tenant_id,
        contact_id=contact.id,
        recipient_name=contact.name,
        total_amount=Decimal(total),
        currency="INR",
        status="draft",
    )
    db.add(invoice)
    db.commit()
    db.refresh(invoice)
    return invoice


def _issued(db: Session, user, contact: Contact) -> Invoice:
    return invoice_issue.issue(
        db,
        user.tenant_id,
        contact.id,
        [IssueLine("Consulting", Decimal("1"), Decimal("1000.00"), "998311", "HRS", 1800)],
        now=MOMENT,
    )



def _app_role_user(owner_session) -> User:
    """A committed workspace and admin, for the tests that go through the API."""
    import uuid

    from app.models.tenant import Tenant

    tenant = Tenant(name=f"Discard {uuid.uuid4().hex[:6]}", currency="INR")
    owner_session.add(tenant)
    owner_session.commit()
    owner_session.refresh(tenant)
    roles = seed_workspace_roles(owner_session, tenant.id)
    user = User(
        email=f"discard_{uuid.uuid4().hex[:8]}@example.com",
        hashed_password=hash_password("SecurePass123!"),
        name="Discard Admin",
        tenant_id=tenant.id,
        role_id=roles[ROLE_ADMIN].id,
    )
    owner_session.add(user)
    owner_session.commit()
    owner_session.refresh(user)
    return user


# ---------------------------------------------------------------------------
# The discard itself
# ---------------------------------------------------------------------------


async def test_a_draft_can_be_discarded(app_role_client, headers_for):
    client, db_session = app_role_client
    test_user = _app_role_user(db_session)
    auth_headers = headers_for(test_user)
    _workspace(db_session, test_user)
    contact = _contact(db_session, test_user)
    draft = _draft(db_session, test_user, contact)
    draft_id = draft.id

    response = await client.delete(
        f"/v1/api/finance/invoices/{draft_id}",
        headers={**auth_headers, "X-Confirm-Password": "SecurePass123!"},
    )

    assert response.status_code == 204, response.text
    db_session.expire_all()
    assert db_session.get(Invoice, draft_id) is None, "the draft is still there"


async def test_the_discard_needs_the_password(
    client: AsyncClient, auth_headers: dict, test_user, db_session: Session
):
    """A session token alone is not enough to throw a document away."""
    _workspace(db_session, test_user)
    contact = _contact(db_session, test_user)
    draft = _draft(db_session, test_user, contact)

    response = await client.delete(
        f"/v1/api/finance/invoices/{draft.id}", headers=auth_headers
    )

    assert response.status_code == 403
    db_session.expire_all()
    assert db_session.get(Invoice, draft.id) is not None


async def test_an_issued_invoice_cannot_be_discarded(
    client: AsyncClient, auth_headers: dict, test_user, db_session: Session
):
    """Voiding is an issued invoice's only exit. It is never deleted."""
    _workspace(db_session, test_user)
    contact = _contact(db_session, test_user)
    issued = _issued(db_session, test_user, contact)
    number = issued.invoice_number
    issued_id = issued.id

    response = await client.delete(
        f"/v1/api/finance/invoices/{issued_id}",
        headers={**auth_headers, "X-Confirm-Password": "SecurePass123!"},
    )

    assert response.status_code == 409, response.text
    assert number in response.text
    db_session.expire_all()
    survivor = db_session.get(Invoice, issued_id)
    assert survivor is not None, "an issued invoice was deleted"
    assert survivor.invoice_number == number


async def test_a_draft_carrying_a_document_or_money_is_refused(
    db_session: Session, make_workspace_user
):
    me = make_workspace_user()
    _workspace(db_session, me)
    contact = _contact(db_session, me)
    service = FinanceService(db_session)

    imported = Invoice(
        tenant_id=me.tenant_id,
        contact_id=contact.id,
        recipient_name=contact.name,
        total_amount=Decimal("500.00"),
        currency="INR",
        status="draft",
        document_issuer="Tally Solutions",
        document_number="TAL/2026-27/0042",
    )
    db_session.add(imported)
    db_session.commit()
    db_session.refresh(imported)

    with pytest.raises(ValueError) as refused:
        service.delete_draft(me.tenant_id, imported.id, actor_id=me.id)
    assert "document your accounting tool issued" in str(refused.value)
    db_session.expire_all()
    assert db_session.get(Invoice, imported.id) is not None

    paid = _draft(db_session, me, contact)
    from app.models.finance import Payment

    db_session.add(
        Payment(
            tenant_id=me.tenant_id,
            invoice_id=paid.id,
            amount=Decimal("100.00"),
            payment_date=MOMENT,
        )
    )
    db_session.commit()

    with pytest.raises(ValueError) as refused_paid:
        service.delete_draft(me.tenant_id, paid.id, actor_id=me.id)
    assert "payment" in str(refused_paid.value)


async def test_a_foreign_draft_is_a_404_not_a_refusal(
    db_session: Session, make_workspace_user
):
    """Another workspace's id must be indistinguishable from an id that is not there."""
    me = make_workspace_user()
    other = make_workspace_user()
    _workspace(db_session, other)
    contact = _contact(db_session, other, name="Somebody Else")
    theirs = _draft(db_session, other, contact)

    from fastapi import HTTPException

    with pytest.raises(HTTPException) as refused:
        FinanceService(db_session).delete_draft(me.tenant_id, theirs.id, actor_id=me.id)
    assert refused.value.status_code == 404
    db_session.expire_all()
    assert db_session.get(Invoice, theirs.id) is not None


# ---------------------------------------------------------------------------
# The void refusal now describes the right invoice
# ---------------------------------------------------------------------------


async def test_voiding_a_draft_says_it_is_a_draft_and_points_at_the_discard(
    db_session: Session, make_workspace_user
):
    me = make_workspace_user()
    _workspace(db_session, me)
    contact = _contact(db_session, me)
    draft = _draft(db_session, me, contact)

    with pytest.raises(ValueError) as refused:
        FinanceService(db_session).void_invoice(
            me.tenant_id, draft.id, reason="Mistake", actor_id=me.id
        )

    message = str(refused.value)
    assert "no serial yet" in message
    assert "draft" in message
    assert "Delete the draft" in message
    # And it no longer describes a document this workspace never made.
    assert "accounting tool" not in message


# ---------------------------------------------------------------------------
# Nothing else moves
# ---------------------------------------------------------------------------


async def test_discarding_a_draft_leaves_the_customer_the_reports_and_the_totals_untouched(
    client: AsyncClient, auth_headers: dict, test_user, db_session: Session
):
    """
    The draft is the only thing that goes. A discarded draft was never money, so
    no report figure may move - and the customer it was being written for is not
    touched at all.
    """
    _workspace(db_session, test_user)
    contact = _contact(db_session, test_user)
    _issued(db_session, test_user, contact)
    draft = _draft(db_session, test_user, contact, total="2500.00")
    draft_id = draft.id

    def snapshot():
        db_session.expire_all()
        report = SalesSummaryService(db_session).get_sales_summary(test_user.tenant_id)
        gst = gst_summary.summarise(
            db_session,
            test_user.tenant_id,
            datetime(2026, 4, 1, tzinfo=timezone.utc),
            datetime(2027, 4, 1, tzinfo=timezone.utc),
        )
        return {
            "invoices": db_session.query(Invoice)
            .filter(Invoice.tenant_id == test_user.tenant_id)
            .count(),
            "this_month_cents": report.this_month.invoiced_cents,
            "receivables_cents": report.receivables.total_cents,
            "top_customers": [(c.name, c.collected_cents) for c in report.top_customers],
            "gst_total": str(gst.taxable_value),
            "gst_invoices": gst.invoice_count,
        }

    before = snapshot()

    response = await client.delete(
        f"/v1/api/finance/invoices/{draft_id}",
        headers={**auth_headers, "X-Confirm-Password": "SecurePass123!"},
    )
    assert response.status_code == 204, response.text

    after = snapshot()
    assert after["invoices"] == before["invoices"] - 1, "something besides the draft went"
    assert after["this_month_cents"] == before["this_month_cents"]
    assert after["receivables_cents"] == before["receivables_cents"]
    assert after["top_customers"] == before["top_customers"]
    assert after["gst_total"] == before["gst_total"]
    assert after["gst_invoices"] == before["gst_invoices"]

    db_session.expire_all()
    assert db_session.get(Contact, contact.id) is not None, "the customer was taken with it"


async def test_the_policy_hides_another_workspaces_invoice(app_role_client):
    """The policy, not the discard route's own scoping.

    The three HTTP tests above prove the discard is confined to the caller's
    workspace. This asks the database: an ordinary app-role session with a tenant
    set sees its own invoice and not another workspace's. Without it this file
    would be app-scoping coverage wearing a policy label.
    """
    from sqlalchemy import text

    from tests.conftest import app_role_sessionmaker

    _, owner_session = app_role_client
    mine = _app_role_user(owner_session)
    theirs = _app_role_user(owner_session)
    my_contact = _contact(owner_session, mine)
    their_contact = _contact(owner_session, theirs)
    my_draft = _draft(owner_session, mine, my_contact)
    their_draft = _draft(owner_session, theirs, their_contact)

    engine, Session = app_role_sessionmaker()
    try:
        with Session() as db:
            db.execute(
                text("SELECT set_config('app.current_tenant', :tenant, true)"),
                {"tenant": str(mine.tenant_id)},
            )
            seen = db.execute(
                text("SELECT count(*) FROM invoices WHERE id = :id"), {"id": my_draft.id}
            ).scalar()
            hidden = db.execute(
                text("SELECT count(*) FROM invoices WHERE id = :id"), {"id": their_draft.id}
            ).scalar()
    finally:
        engine.dispose()

    assert seen == 1, "the app role cannot see this workspace's own draft"
    assert hidden == 0, (
        "the app role read another workspace's invoice with its own tenant set: "
        f"{hidden}. Row level security is not enforcing the policy."
    )
