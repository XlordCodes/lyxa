# tests/integration/test_money_concurrency.py
"""
Two payments at once must not both fit in a balance that only covers one.

This is the test the checklist asks for by name: a balance must never go
negative, and a credit must never apply twice. It runs two real database
sessions in two threads against the real database, because a mocked session
would test the mock's locking rather than Postgres's.

The lock is `SELECT ... FOR UPDATE` on the invoice row, taken before the balance
is read. Without it both transactions read the same balance, both decide there is
room, and both commit - which is how an invoice for ₹1,000 ends up paid twice.
"""

import threading
from decimal import Decimal

import pytest
from fastapi import HTTPException
from sqlalchemy.orm import sessionmaker

from app.database import engine
from app.models.auth import User
from app.models.crm import Contact
from app.models.finance import Invoice, InvoiceItem, Payment
from app.models.tenant import Tenant
from app.schemas.finance import PaymentCreate
from app.services.finance_service import FinanceService

pytestmark = pytest.mark.asyncio

Session = sessionmaker(bind=engine, autoflush=False, autocommit=False)


@pytest.fixture
def committed_invoice():
    """
    A workspace, a customer and an invoice, committed by a real session.

    The test's own session is wrapped so nothing it writes is visible outside it,
    which is the right default and the wrong one here: the two threads have to
    see the same invoice, or the test would be two payments to nothing.
    """
    import uuid

    session = Session()
    tenant = Tenant(name=f"Concurrency {uuid.uuid4().hex[:6]}")
    session.add(tenant)
    session.commit()
    session.refresh(tenant)

    user = User(
        email=f"concurrent_{uuid.uuid4().hex[:8]}@example.com",
        hashed_password="x",
        name="Concurrent Owner",
        tenant_id=tenant.id,
    )
    session.add(user)
    session.commit()
    session.refresh(user)

    contact = Contact(tenant_id=tenant.id, name="Concurrent Customer", owner_id=user.id)
    session.add(contact)
    session.commit()
    session.refresh(contact)

    invoice = Invoice(
        tenant_id=tenant.id,
        contact_id=contact.id,
        total_amount=Decimal("1000.00"),
        status="issued",
    )
    session.add(invoice)
    session.commit()
    session.refresh(invoice)
    session.add(
        InvoiceItem(
            invoice_id=invoice.id,
            tenant_id=tenant.id,
            description="One thing",
            quantity=1,
            unit_price=Decimal("1000.00"),
        )
    )
    session.commit()

    created = (tenant.id, user.id, contact.id, invoice.id)
    session.close()

    try:
        yield invoice.id, tenant.id
    finally:
        cleanup = Session()
        try:
            cleanup.query(Payment).filter(Payment.invoice_id == created[3]).delete()
            cleanup.query(InvoiceItem).filter(InvoiceItem.invoice_id == created[3]).delete()
            cleanup.query(Invoice).filter(Invoice.id == created[3]).delete()
            cleanup.query(Contact).filter(Contact.id == created[2]).delete()
            cleanup.query(User).filter(User.id == created[1]).delete()
            cleanup.query(Tenant).filter(Tenant.id == created[0]).delete()
            cleanup.commit()
        finally:
            cleanup.close()


def _pay_in_thread(
    invoice_id: int, tenant_id: int, amount: str, results: list, index: int, reference: str = None
):
    """One payment, in its own session, so it really is a separate transaction."""
    session = Session()
    try:
        service = FinanceService(session)
        service.process_payment(
            tenant_id,
            PaymentCreate(
                invoice_id=invoice_id,
                amount=Decimal(amount),
                method="cash",
                reference_id=reference or f"concurrent-{index}",
            ),
        )
        results[index] = "paid"
    except HTTPException as exc:
        results[index] = f"refused:{exc.status_code}"
    except Exception as exc:  # pragma: no cover - a lock that deadlocks is a finding
        results[index] = f"error:{type(exc).__name__}"
    finally:
        session.close()


async def test_two_payments_at_once_cannot_both_fit_in_one_balance(committed_invoice):
    invoice_id, tenant_id = committed_invoice

    results = [None, None]
    threads = [
        threading.Thread(target=_pay_in_thread, args=(invoice_id, tenant_id, "600.00", results, 0)),
        threading.Thread(target=_pay_in_thread, args=(invoice_id, tenant_id, "600.00", results, 1)),
    ]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join(timeout=20)

    assert sorted(results) == ["paid", "refused:400"], results

    check = Session()
    try:
        fresh = check.get(Invoice, invoice_id)
        paid = sum((Decimal(str(p.amount)) for p in fresh.payments), Decimal("0"))
        assert paid == Decimal("600.00"), f"two payments landed: {paid}"
        assert Decimal(str(fresh.total_amount)) - paid == Decimal("400.00")
    finally:
        check.close()


async def test_the_same_payment_reference_applies_once(committed_invoice):
    """
    A retry is not a second payment.

    The provider's reference is the key, and the second delivery is a no-op that
    answers with the invoice rather than with an error: a client that never saw
    the first answer must not be told its payment failed.
    """
    invoice_id, tenant_id = committed_invoice

    # The same provider reference twice: that is what a retry looks like.
    results = [None, None]
    for index in range(2):
        _pay_in_thread(invoice_id, tenant_id, "250.00", results, index, reference="pay-once-1")

    assert results == ["paid", "paid"], results

    check = Session()
    try:
        fresh = check.get(Invoice, invoice_id)
        paid = sum((Decimal(str(p.amount)) for p in fresh.payments), Decimal("0"))
        assert paid == Decimal("250.00"), f"the retry applied twice: {paid}"
    finally:
        check.close()
