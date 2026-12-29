# tests/integration/test_money_invariant.py
"""
The money invariant, asserted over a sequence of operations.

An invoice has to balance after every mutation, not after the happy path: its
total equals the sum of its line items, payments never exceed the total, the
status agrees with what has been paid, and the ledger carries one debit for the
invoice and one credit for each payment.

The invariant as usually stated - "an invoice total always equals the sum of
payments applied to it" - is false for every invoice nobody has paid yet, so it
is written here as the relationship that is true at every status:

    paid      -> payments == total, and the total is positive
    partial   -> 0 < payments < total
    draft/sent/overdue -> payments == 0
    cancelled -> payments == 0
    always    -> payments <= total, total == sum(items), ledger agrees

The paths that can touch an invoice or its payments today are creating one and
recording a payment. Deleting a payment, editing an amount and voiding an
invoice do not exist yet; test_the_finance_mutations_are_all_covered fails when
one appears, so a new path cannot land without being put through the same
invariant. The four negative checks below show the checker catches exactly the
mistakes those paths would make.
"""

import random
import uuid
from datetime import datetime, timezone
from decimal import ROUND_HALF_UP, Decimal

import pytest
from httpx import AsyncClient
from sqlalchemy.orm import Session

from app.main import app
from app.models.crm import Contact
from app.models.finance import CreditNote, Invoice, LedgerEntry, Payment

from tests.integration.money_fixtures import issue_invoice_for_payment

pytestmark = pytest.mark.asyncio

ZERO = Decimal("0")

# What a mutation of an invoice or its payments can do, as routes. The property
# test below exercises every entry that changes money; an entry listed as
# "no money" is a mutation that cannot move a total, a payment or the ledger.
MONEY_MUTATIONS = {
    ("POST", "/v1/api/finance/invoices"),
    ("POST", "/v1/api/finance/invoices/issue"),
    # Issuing a draft turns a form into a bill: it assigns the serial, computes
    # the tax and writes the ledger, exactly like issuing a new invoice.
    ("POST", "/v1/api/finance/invoices/{invoice_id}/issue"),
    ("POST", "/v1/api/finance/payments"),
    # A quote conversion issues an invoice: it creates the total the customer
    # owes and the ledger entry behind it. Covered by
    # test_a_converted_quote_issues_an_invoice_whose_books_balance below.
    ("POST", "/v1/api/quotes/{quote_id}/convert"),
    # Running a recurring schedule issues an invoice: a total, a serial and a
    # ledger entry. Covered by
    # test_a_recurring_run_issues_an_invoice_whose_books_balance below.
    ("POST", "/v1/api/finance/recurring-invoices/{schedule_id}/run-now"),
    # A credit note takes money off what the customer owes and writes the mirror
    # of the invoice's ledger entries. Covered by
    # test_a_credit_note_keeps_the_books_balanced below.
    ("POST", "/v1/api/finance/invoices/{invoice_id}/credit-notes"),
}

#: Finance mutations that cannot move money, each with the reason it is here.
NO_MONEY_EFFECT: set[tuple[str, str]] = {
    # Attaches the document the accounting tool issued. It writes the issuer,
    # the number, the date and a file id, and touches no amount, no ledger entry
    # and no status.
    ("PUT", "/v1/api/finance/invoices/{invoice_id}/document"),
    # Voids an invoice we issued. It moves no money: it refuses any invoice with
    # a payment against it, writes no amount and no ledger entry, and only marks
    # the row cancelled with a reason. The books are asserted after a void in
    # test_void_invoice.py, which is where that belongs.
    ("POST", "/v1/api/finance/invoices/{invoice_id}/void"),
    # Emails an issued invoice with its PDF. It writes no amount, no payment and
    # no ledger entry: it renders a document and hands it to the mailer.
    ("POST", "/v1/api/finance/invoices/{invoice_id}/send-email"),
    # Cancels the invoice's pay link. It increments a version number and writes an
    # audit row; no amount, no payment, no status and no ledger entry is touched,
    # and the invoice balances afterwards exactly as it did before.
    ("POST", "/v1/api/finance/invoices/{invoice_id}/pay-link/revoke"),
    # Creating, editing and ending a recurring schedule writes a standing
    # instruction, not money. What can issue an invoice is run-now, above.
    ("POST", "/v1/api/finance/recurring-invoices"),
    ("PATCH", "/v1/api/finance/recurring-invoices/{schedule_id}"),
    ("DELETE", "/v1/api/finance/recurring-invoices/{schedule_id}"),
    # Connects the workspace's payment provider: it stores credentials and moves
    # no money. What can move money is the webhook, which is outside /finance and
    # is covered in tests/integration/test_pay_provider.py.
    ("PUT", "/v1/api/finance/payments-provider"),
    # Disconnecting forgets the credentials. It moves no money; it stops future
    # links from taking any.
    ("DELETE", "/v1/api/finance/payments-provider"),
    # Writes a quote. It creates a price, not money owed: no invoice, no ledger
    # entry, and nothing a customer is billed for until it is converted.
    ("POST", "/v1/api/quotes"),
    # Correcting a quote changes a price, not money: the totals are recomputed
    # from the lines, no invoice or ledger entry is written, and what a customer
    # owes still starts at conversion.
    ("PUT", "/v1/api/quotes/{quote_id}"),
    # Moves a quote's own status. It writes a timestamp and an audit row and
    # touches no amount, no invoice and no ledger entry; what the status gates is
    # the conversion, which is in MONEY_MUTATIONS above.
    ("PATCH", "/v1/api/quotes/{quote_id}/status"),
    # Stops or resumes reminders on one invoice. It moves no money: it sets or
    # clears one timestamp and writes an audit row, and the balance it protects
    # is asserted in test_dunning.py.
    ("POST", "/v1/api/finance/invoices/{invoice_id}/chase"),
    # Turns the reminder sweep on or off for the workspace. Same: a boolean and
    # an audit row, no amount and no ledger entry.
    ("PATCH", "/v1/api/finance/dunning"),
    # Moves an invoice to another customer in the same workspace. It changes
    # whose the invoice is and writes an audit row; the total, the payments and
    # the ledger entries are untouched, which is what makes the customer delete
    # safe to follow - the money record does not move when the name does.
    ("PATCH", "/v1/api/finance/invoices/{invoice_id}/customer"),
    # Sends the attached document to the customer. It reads the invoice, uploads
    # a file and writes a chat message; it changes no amount, no payment, no
    # ledger entry and no invoice status.
    ("POST", "/v1/api/finance/invoices/{invoice_id}/send-document"),
    # Throws away a draft that was never issued. It refuses anything carrying a
    # serial, a document or a payment, so it can only remove a row that was never
    # money; it writes an audit row and no amount. The books are asserted after a
    # discard in test_discard_draft_invoice.py.
    ("DELETE", "/v1/api/finance/invoices/{invoice_id}"),
    # Discards a draft quote. A draft has never been sent or accepted, so it is
    # not money: it writes an audit row and deletes a form nobody sent.
    ("DELETE", "/v1/api/quotes/{quote_id}"),
    # Names the customer on an accepted quote that has none. It writes one
    # contact id and an audit row; every amount on the quote is untouched, which
    # the test in test_quote_freeze_and_discard.py asserts.
    ("POST", "/v1/api/quotes/{quote_id}/contact"),
    # Starts a draft revision of a quote. It copies the lines and writes a new
    # row in draft: nothing is issued, no serial is taken, no ledger entry.
    ("POST", "/v1/api/quotes/{quote_id}/revise"),
}


# =============================================================================
# The invariant
# =============================================================================

def assert_books_balance(db: Session, invoice_id: int) -> None:
    """Everything that must be true of one invoice, whatever was just done to it."""
    db.expire_all()
    invoice = db.get(Invoice, invoice_id)
    assert invoice is not None, f"Invoice {invoice_id} disappeared"

    total = Decimal(str(invoice.total_amount))
    items_total = sum(
        (
            # A line's taxable value is its rounded quantity times price; a
            # fractional quantity times a price is not always two decimal
            # places, and the invoice total is.
            Decimal(str(item.taxable_value))
            if item.taxable_value is not None
            else (Decimal(str(item.quantity)) * Decimal(str(item.unit_price))).quantize(
                Decimal("0.01"), rounding=ROUND_HALF_UP
            )
            for item in invoice.items
        ),
        ZERO,
    )
    # An issued invoice charges tax on top of its lines; an imported one has no
    # tax_total of ours and the two are the same number.
    tax_total = Decimal(str(invoice.tax_total or 0))
    payments_total = sum((Decimal(str(p.amount)) for p in invoice.payments), ZERO)
    # Credit notes take money off the invoice without touching its total, so an
    # invoice is settled when what was paid and what was credited together cover
    # it - not when the payments alone do.
    credited_total = sum((Decimal(str(n.amount)) for n in invoice.credit_notes), ZERO)

    assert total == items_total + tax_total, (
        f"Invoice {invoice_id}: total {total} does not equal its line items "
        f"{items_total} plus tax {tax_total}"
    )
    assert payments_total <= total, (
        f"Invoice {invoice_id}: {payments_total} paid against a total of {total}"
    )
    assert payments_total + credited_total <= total, (
        f"Invoice {invoice_id}: {payments_total} paid and {credited_total} credited "
        f"against a total of {total}"
    )

    settled = payments_total + credited_total
    if invoice.status == "paid":
        assert settled == total and total > ZERO, (
            f"Invoice {invoice_id}: status paid but {settled} of {total} is paid or credited"
        )
    elif invoice.status == "partial":
        assert ZERO < settled < total, (
            f"Invoice {invoice_id}: status partial but {settled} of {total} is paid or credited"
        )
    elif invoice.status in ("draft", "sent", "overdue", "issued"):
        assert payments_total == ZERO, (
            f"Invoice {invoice_id}: status {invoice.status} with {payments_total} paid"
        )
    elif invoice.status == "cancelled":
        assert payments_total == ZERO, (
            f"Invoice {invoice_id}: cancelled with {payments_total} paid"
        )
    else:
        pytest.fail(f"Invoice {invoice_id}: unknown status {invoice.status!r}")

    entries = db.query(LedgerEntry).filter(
        LedgerEntry.tenant_id == invoice.tenant_id,
        LedgerEntry.reference_entity.in_(("Invoice", "Payment")),
    ).all()
    debits = sum(
        (Decimal(str(e.amount)) for e in entries
         if e.reference_entity == "Invoice" and e.reference_id == invoice_id and e.transaction_type == "debit"),
        ZERO,
    )
    payment_ids = {p.id for p in invoice.payments}
    credits = sum(
        (Decimal(str(e.amount)) for e in entries
         if e.reference_entity == "Payment" and e.reference_id in payment_ids and e.transaction_type == "credit"),
        ZERO,
    )

    assert debits == total, f"Invoice {invoice_id}: ledger debits {debits} against a total of {total}"

    assert credits == payments_total, (
        f"Invoice {invoice_id}: ledger credits {credits} against {payments_total} paid"
    )


# =============================================================================
# Helpers
# =============================================================================

def _contact(db: Session, tenant_id: int, owner_id: int) -> Contact:
    contact = Contact(
        tenant_id=tenant_id,
        name="Invariant Co",
        phone=f"+1555{uuid.uuid4().int % 10**7:07d}",
        owner_id=owner_id,
    )
    db.add(contact)
    db.commit()
    db.refresh(contact)
    return contact


async def _create_invoice(client: AsyncClient, headers: dict, contact_id: int, rng: random.Random) -> int:
    items = [
        {
            "description": f"Item {n}",
            "quantity": rng.randint(1, 4),
            "unit_price": f"{rng.randint(1, 250)}.{rng.choice(['00', '25', '50', '99'])}",
        }
        for n in range(rng.randint(1, 3))
    ]
    response = await client.post(
        "/v1/api/finance/invoices",
        json={"contact_id": contact_id, "items": items},
        headers=headers,
    )
    assert response.status_code == 201, response.text
    return response.json()["id"]



async def _issue_invoice(client: AsyncClient, headers: dict, contact_id: int, rng: random.Random) -> int:
    """An invoice Lyxa issues itself, which carries tax the lines do not."""
    items = [
        {
            "description": f"Service {n}",
            "quantity": f"{rng.randint(1, 4)}.{rng.choice(['0', '5'])}",
            "unit_price": f"{rng.randint(1, 250)}.{rng.choice(['00', '25', '50', '99'])}",
            "hsn_sac": "998311",
            "unit": "HRS",
            "tax_rate_bp": rng.choice([0, 500, 1200, 1800]),
        }
        for n in range(rng.randint(1, 3))
    ]
    response = await client.post(
        "/v1/api/finance/invoices/issue",
        json={"contact_id": contact_id, "items": items},
        headers=headers,
    )
    assert response.status_code == 201, response.text
    return response.json()["id"]


def _make_it_a_gst_workspace(db: Session, tenant_id: int, contact: Contact) -> None:
    """A workspace that can issue: its own tax identity and a customer state."""
    from app.models.tenant import Tenant

    tenant = db.get(Tenant, tenant_id)
    tenant.legal_name = tenant.legal_name or "Invariant Trading"
    tenant.gstin = "33AABCN1234M1Z5"
    tenant.state_code = "33"
    tenant.address_line1 = "12 Mount Road"
    tenant.currency = "INR"
    contact.billing_state_code = contact.billing_state_code or "29"
    db.commit()

async def _pay(client: AsyncClient, headers: dict, invoice_id: int, amount: Decimal):
    return await client.post(
        "/v1/api/finance/payments",
        json={"invoice_id": invoice_id, "amount": f"{amount:.2f}", "method": "bank_transfer"},
        headers=headers,
    )


# =============================================================================
# The property test
# =============================================================================

@pytest.mark.parametrize("seed", range(6))
async def test_books_balance_after_every_operation(
    client: AsyncClient, auth_headers: dict, test_user, db_session: Session, seed: int
):
    rng = random.Random(seed)
    contact = _contact(db_session, test_user.tenant_id, test_user.id)
    _make_it_a_gst_workspace(db_session, test_user.tenant_id, contact)
    outstanding: dict[int, Decimal] = {}

    for _ in range(10):
        choice = rng.choice(
            ["new_invoice", "issue_invoice", "issue_draft", "payment", "payment", "overpay", "payment"]
        )

        if choice == "issue_invoice":
            invoice_id = await _issue_invoice(client, auth_headers, contact.id, rng)
            invoice = db_session.get(Invoice, invoice_id)
            db_session.refresh(invoice)
            outstanding[invoice_id] = Decimal(str(invoice.total_amount))

        elif choice == "new_invoice":
            # A draft is created and left alone. It has no serial and no tax
            # document, so it is not money and never enters `outstanding`;
            # paying one is the refusal `test_a_draft_invoice_cannot_be_paid`
            # covers.
            await _create_invoice(client, auth_headers, contact.id, rng)

        elif choice == "issue_draft":
            # The draft form writes a draft, then the workspace issues it: the
            # same money as issuing a new invoice, by the other route.
            invoice_id = await _create_invoice(client, auth_headers, contact.id, rng)
            await _issue_draft(client, auth_headers, db_session, invoice_id)
            invoice = db_session.get(Invoice, invoice_id)
            db_session.refresh(invoice)
            outstanding[invoice_id] = Decimal(str(invoice.total_amount))

        elif not outstanding:
            invoice_id = await _issue_invoice(client, auth_headers, contact.id, rng)
            invoice = db_session.get(Invoice, invoice_id)
            db_session.refresh(invoice)
            outstanding[invoice_id] = Decimal(str(invoice.total_amount))

        elif choice == "overpay":
            invoice_id = rng.choice(sorted(outstanding))
            response = await _pay(client, auth_headers, invoice_id, outstanding[invoice_id] + Decimal("10.00"))
            assert response.status_code == 400, (
                f"Overpayment of invoice {invoice_id} was accepted: {response.status_code} {response.text}"
            )

        else:
            invoice_id = rng.choice(sorted(outstanding))
            remaining = outstanding[invoice_id]
            if remaining == ZERO:
                continue
            # A partial payment most of the time, the remainder sometimes.
            amount = remaining if rng.random() < 0.4 else Decimal(rng.randint(1, max(1, int(remaining * 100) - 1))) / 100
            response = await _pay(client, auth_headers, invoice_id, amount)
            assert response.status_code == 200, response.text
            outstanding[invoice_id] = remaining - amount

        for invoice_id in outstanding:
            assert_books_balance(db_session, invoice_id)


async def test_a_full_sequence_ends_with_a_paid_invoice(
    client: AsyncClient, auth_headers: dict, test_user, db_session: Session
):
    """The sequence above must be able to reach the paid state, or it proves little."""
    contact = _contact(db_session, test_user.tenant_id, test_user.id)
    _make_it_a_gst_workspace(db_session, test_user.tenant_id, contact)
    invoice_id = await _issue_invoice(client, auth_headers, contact.id, random.Random(0))
    invoice = db_session.get(Invoice, invoice_id)
    db_session.refresh(invoice)

    response = await _pay(client, auth_headers, invoice_id, Decimal(str(invoice.total_amount)))
    assert response.status_code == 200, response.text
    assert response.json()["status"] == "paid"
    assert_books_balance(db_session, invoice_id)


# =============================================================================
# The guard: every finance mutation is accounted for
# =============================================================================

def test_the_finance_mutations_are_all_covered():
    """
    A route that can move money has to be in MONEY_MUTATIONS and go through the
    property test, or be listed in NO_MONEY_EFFECT with a reason. Deleting a
    payment, editing an invoice amount and voiding an invoice do not exist yet;
    the day one lands, this fails and names it.
    """
    from tests.route_table import app_routes

    mutations = {
        (method, path)
        for path, route in app_routes()
        if path.startswith(("/v1/api/finance", "/v1/api/quotes"))
        for method in route.methods
        if method in ("POST", "PUT", "PATCH", "DELETE")
    }
    uncovered = mutations - MONEY_MUTATIONS - NO_MONEY_EFFECT
    assert not uncovered, (
        "These finance mutations are not covered by the money invariant:\n"
        + "\n".join(f"  {method} {path}" for method, path in sorted(uncovered))
    )
    stale = (MONEY_MUTATIONS | NO_MONEY_EFFECT) - mutations
    assert not stale, f"MONEY_MUTATIONS lists routes that no longer exist: {sorted(stale)}"


# =============================================================================
# Negative checks: the invariant bites
# =============================================================================

async def _issue_draft(client: AsyncClient, auth_headers: dict, db_session, invoice_id: int, rate_bp: int = 1800) -> int:
    """Issue a draft through the route, with the tax details its form omits."""
    invoice = db_session.get(Invoice, invoice_id)
    db_session.refresh(invoice)
    response = await client.post(
        f"/v1/api/finance/invoices/{invoice_id}/issue",
        json={
            "items": [
                {"item_id": item.id, "hsn_sac": "998311", "unit": "HRS", "tax_rate_bp": rate_bp}
                for item in invoice.items
            ]
        },
        headers=auth_headers,
    )
    assert response.status_code == 200, response.text
    return response.json()["id"]


async def _paid_invoice(client, auth_headers, test_user, db_session, amount="100.00"):
    """An issued invoice, paid in full: a draft cannot take a payment."""
    contact = _contact(db_session, test_user.tenant_id, test_user.id)
    invoice_id = await issue_invoice_for_payment(
        client, auth_headers, db_session, test_user.tenant_id, contact.id, amount
    )
    assert (await _pay(client, auth_headers, invoice_id, Decimal(amount))).status_code == 200
    assert_books_balance(db_session, invoice_id)
    return invoice_id


async def test_a_deleted_payment_breaks_the_invariant(
    client: AsyncClient, auth_headers: dict, test_user, db_session: Session
):
    """Deleting a payment without reversing its status and ledger entry."""
    invoice_id = await _paid_invoice(client, auth_headers, test_user, db_session)
    payment = db_session.query(Payment).filter(Payment.invoice_id == invoice_id).one()
    db_session.delete(payment)
    db_session.commit()

    with pytest.raises(AssertionError):
        assert_books_balance(db_session, invoice_id)


async def test_an_edited_total_breaks_the_invariant(
    client: AsyncClient, auth_headers: dict, test_user, db_session: Session
):
    """Editing an invoice amount without touching its items."""
    invoice_id = await _paid_invoice(client, auth_headers, test_user, db_session)
    invoice = db_session.get(Invoice, invoice_id)
    invoice.total_amount = Decimal("250.00")
    db_session.commit()

    with pytest.raises(AssertionError):
        assert_books_balance(db_session, invoice_id)


async def test_a_voided_invoice_with_payments_breaks_the_invariant(
    client: AsyncClient, auth_headers: dict, test_user, db_session: Session
):
    """Voiding an invoice that has been paid, leaving the payment in place."""
    invoice_id = await _paid_invoice(client, auth_headers, test_user, db_session)
    invoice = db_session.get(Invoice, invoice_id)
    invoice.status = "cancelled"
    db_session.commit()

    with pytest.raises(AssertionError):
        assert_books_balance(db_session, invoice_id)


async def test_a_missing_ledger_entry_breaks_the_invariant(
    client: AsyncClient, auth_headers: dict, test_user, db_session: Session
):
    """Recording a payment without its credit."""
    invoice_id = await _paid_invoice(client, auth_headers, test_user, db_session)
    payment = db_session.query(Payment).filter(Payment.invoice_id == invoice_id).one()
    credit = db_session.query(LedgerEntry).filter(
        LedgerEntry.reference_entity == "Payment", LedgerEntry.reference_id == payment.id
    ).one()
    db_session.delete(credit)
    db_session.commit()

    with pytest.raises(AssertionError):
        assert_books_balance(db_session, invoice_id)


# =============================================================================
# A quote conversion is a money mutation too
# =============================================================================

async def test_a_converted_quote_issues_an_invoice_whose_books_balance(
    client: AsyncClient, auth_headers: dict, test_user, db_session: Session
):
    """
    The quote routes live outside /v1/api/finance, but a conversion issues an
    invoice: it creates the total the customer owes and the ledger entry behind
    it. So it gets the same treatment as the finance mutations - a real quote,
    accepted, converted, and the books asserted afterwards.

    The totals are compared with the quote's own, because a conversion that
    re-priced the lines would balance its books and still bill the customer
    something other than what they accepted.
    """
    contact = _contact(db_session, test_user.tenant_id, test_user.id)
    _make_it_a_gst_workspace(db_session, test_user.tenant_id, contact)

    items = [
        {
            "description": f"Service {n}",
            "quantity": "2",
            "unit_price": f"{120 + n}.50",
            "hsn_sac": "998311",
            "unit": "HRS",
            "tax_rate_bp": 1800,
        }
        for n in range(2)
    ]
    created = await client.post(
        "/v1/api/quotes", json={"contact_id": contact.id, "items": items}, headers=auth_headers
    )
    assert created.status_code == 201, created.text
    quote = created.json()

    accepted = await client.patch(
        f"/v1/api/quotes/{quote['id']}/status", json={"status": "accepted"}, headers=auth_headers
    )
    assert accepted.status_code == 200, accepted.text

    converted = await client.post(f"/v1/api/quotes/{quote['id']}/convert", headers=auth_headers)
    assert converted.status_code == 200, converted.text
    invoice_id = converted.json()["invoice_id"]

    invoice = db_session.get(Invoice, invoice_id)
    db_session.refresh(invoice)
    assert Decimal(str(invoice.total_amount)) == Decimal(quote["total_amount"])
    assert_books_balance(db_session, invoice_id)


async def test_a_credit_note_keeps_the_books_balanced(
    client: AsyncClient, auth_headers: dict, test_user, db_session: Session
):
    """
    A credit note is a money mutation: it takes an amount off what is owed and
    writes the mirror of the invoice's ledger entries. So it gets the same
    treatment as the other three - the invoice's own invariant is asserted after
    it, the credit is checked against the amount, and the invoice can still be
    settled afterwards.

    The ledger check is the interesting one: an invoice debits receivable and
    credits revenue and tax payable, and a credit note that only touched the
    receivable would leave the tax summary saying the workspace collected tax it
    has since given back.
    """
    contact = _contact(db_session, test_user.tenant_id, test_user.id)
    _make_it_a_gst_workspace(db_session, test_user.tenant_id, contact)
    invoice_id = await _issue_invoice(client, auth_headers, contact.id, random.Random(7))
    assert_books_balance(db_session, invoice_id)

    db_session.expire_all()
    invoice = db_session.get(Invoice, invoice_id)
    total = Decimal(str(invoice.total_amount))
    amount = (total / 4).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)

    credited = await client.post(
        f"/v1/api/finance/invoices/{invoice_id}/credit-notes",
        json={"amount": f"{amount:.2f}", "reason": "Part of the order returned"},
        headers=auth_headers,
    )
    assert credited.status_code == 200, credited.text
    assert Decimal(str(credited.json()["amount_credited"])) == amount
    assert Decimal(str(credited.json()["balance"])) == total - amount

    # The invoice's own invariant still holds, and the credit is accounted for.
    assert_books_balance(db_session, invoice_id)

    db_session.expire_all()
    note = db_session.query(CreditNote).filter(CreditNote.invoice_id == invoice_id).one()
    entries = db_session.query(LedgerEntry).filter(
        LedgerEntry.tenant_id == invoice.tenant_id,
        LedgerEntry.reference_entity == "CreditNote",
        LedgerEntry.reference_id == note.id,
    ).all()
    assert entries, "the credit note wrote no ledger entries"
    receivable = sum(
        (Decimal(str(e.amount)) for e in entries
         if e.account == "receivable" and e.transaction_type == "credit"),
        ZERO,
    )
    reversed_side = sum(
        (Decimal(str(e.amount)) for e in entries
         if e.account in ("revenue", "tax_payable") and e.transaction_type == "debit"),
        ZERO,
    )
    assert receivable == amount, f"receivable credited {receivable} against a note of {amount}"
    assert reversed_side == amount, (
        f"revenue and tax debited {reversed_side} against a note of {amount}"
    )

    # And the split is the invoice's own: the note takes revenue and tax off in
    # the proportions the invoice charged them. A note that reversed the whole
    # amount against revenue alone would balance this invoice and still tell the
    # tax summary that no tax was given back.
    db_session.expire_all()
    invoice = db_session.get(Invoice, invoice_id)
    subtotal = Decimal(str(invoice.subtotal))
    expected_revenue = (amount * subtotal / total).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
    revenue = sum(
        (Decimal(str(e.amount)) for e in entries
         if e.account == "revenue" and e.transaction_type == "debit"),
        ZERO,
    )
    assert revenue == expected_revenue, (
        f"revenue debited {revenue} against {expected_revenue}: the note did not reverse the "
        f"invoice's own revenue and tax split ({subtotal} of {total})"
    )

    # And what is left can still be paid, reaching a paid invoice whose books
    # balance: a credit is not a hole in the invoice.
    paid = await _pay(client, auth_headers, invoice_id, total - amount)
    assert paid.status_code == 200, paid.text
    assert paid.json()["status"] == "paid", paid.text
    assert Decimal(str(paid.json()["balance"])) == ZERO
    assert_books_balance(db_session, invoice_id)


async def test_a_recurring_run_issues_an_invoice_whose_books_balance(
    client: AsyncClient, auth_headers: dict, test_user, db_session: Session
):
    """
    A recurring run is a money mutation outside the invoice routes, so it gets the
    same treatment: a real schedule, run, and the books asserted afterwards. The
    total is compared with the schedule's own lines, because a run that re-priced
    them would balance its books and still bill the customer something else.
    """
    contact = _contact(db_session, test_user.tenant_id, test_user.id)
    _make_it_a_gst_workspace(db_session, test_user.tenant_id, contact)

    items = [
        {
            "description": "Monthly retainer",
            "quantity": "1",
            "unit_price": "25000.00",
            "hsn_sac": "998311",
            "unit": "MON",
            "tax_rate_bp": 1800,
        }
    ]
    created = await client.post(
        "/v1/api/finance/recurring-invoices",
        json={
            "name": "Retainer",
            "contact_id": contact.id,
            "frequency": "monthly",
            "start_on": datetime.now(timezone.utc).date().isoformat(),
            "items": items,
        },
        headers=auth_headers,
    )
    assert created.status_code == 201, created.text

    run = await client.post(
        f"/v1/api/finance/recurring-invoices/{created.json()['id']}/run-now",
        headers=auth_headers,
    )
    assert run.status_code == 200, run.text
    invoice_id = run.json()["last_invoice_id"]

    # 25,000 plus 18% is 29,500 - the schedule's own numbers, not a re-price.
    invoice = db_session.get(Invoice, invoice_id)
    db_session.refresh(invoice)
    assert Decimal(str(invoice.total_amount)) == Decimal("29500.00")
    assert_books_balance(db_session, invoice_id)
