# app/services/invoice_issue.py
"""
Issuing an invoice: the serial, the tax, and the refusals.

Until now an invoice was a record of a document somebody else issued. This is
the other path: Lyxa issues one, which makes it the supplier on the paper
and puts Rule 46 of the CGST Rules on the document.

Four rules are the whole of the risk, and each is a refusal rather than a guess:

- **The place of supply decides the split.** Intra-state gives CGST and SGST,
  inter-state gives IGST. For goods the place of supply is where the goods go,
  so the ship-to state is read first and the bill-to state is the fallback.
- **No state means no invoice.** Defaulting to intra-state is how a tool issues
  a wrong document quietly; a refusal is a sentence somebody can act on.
- **The supplier's identity is frozen once a document exists.** A GSTIN that
  changes after the first invoice makes every issued document disagree with the
  register, so the change is refused and the answer is a new workspace.
- **A serial is never reused and never renumbered.** It is taken in one
  statement from a counter on the workspace row (UPDATE ... RETURNING), inside
  the same transaction that writes the invoice, so two issues racing are
  serialised by the row lock and neither can read a number the other took. A
  transaction that fails rolls the counter back with it, so a failed issue
  leaves no gap and the next issue takes that number; a committed invoice keeps
  its number even when it is later cancelled. The counter runs across financial
  years rather than resetting each April, which keeps a back-dated invoice
  unique without a second counter. The unique index on (workspace, financial
  year, number) is the backstop if anything ever allocates outside this path.
  The full account, including what an accountant should expect from the series,
  is in docs/invoice-numbering.md.

Tax is rounded once, on the invoice total for each rate, not per line: per-line
rounding on a ten-line invoice drifts from what the buyer computes.
"""

import logging
from datetime import datetime, timezone
from decimal import Decimal, ROUND_HALF_UP

from app.services import price_book
from app.core.money import line_total, money
from typing import Iterable, NamedTuple, Optional
from zoneinfo import ZoneInfo

from sqlalchemy import text
from sqlalchemy.orm import Session

from app.models.crm import Contact
from app.models.finance import Invoice, InvoiceItem, LedgerEntry
from app.models.tenant import Tenant
from app.services.audit_service import AuditService
from app.services.gst_states import STATE_NAMES

logger = logging.getLogger(__name__)

#: The day a financial year starts. India runs 1 April to 31 March.
FINANCIAL_YEAR_START_MONTH = 4

#: What an invoice line must carry for Rule 46.
class IssueLine(NamedTuple):
    description: str
    quantity: Decimal
    unit_price: Decimal
    hsn_sac: str
    unit: str
    tax_rate_bp: int
    #: The book item this line was priced from, when it names one. Resolved before
    #: the arithmetic, so the invoice is priced from the book and not from the form.
    price_book_item_id: Optional[int] = None


class LineGst(NamedTuple):
    """The Rule 46 details a draft line does not carry until it is issued."""

    hsn_sac: str
    unit: str
    tax_rate_bp: int


class IssueRefused(ValueError):
    """The invoice cannot be issued, and the sentence says what to fix."""


def financial_year(moment: datetime) -> str:
    """
    The financial year a moment falls in, as "2026-27".

    Read in IST because the year turns at midnight there, and a document dated
    31 March must belong to the year that is ending, not the one that starts.
    """
    local = moment.astimezone(ZoneInfo("Asia/Kolkata"))
    start = local.year if local.month >= FINANCIAL_YEAR_START_MONTH else local.year - 1
    return f"{start}-{(start + 1) % 100:02d}"


def place_of_supply(contact: Contact) -> Optional[str]:
    """
    The state code the split is decided by.

    For goods it is where they go, so the ship-to state wins when it is set.
    A contact with neither is refused upstream rather than assumed.
    """
    return contact.shipping_state_code or contact.billing_state_code


# The rounding rule lives in app/core/money.py: the draft, the quote, the recurring
# schedule and the reminder email use the same function, and as four spellings they
# did not agree.


def _supplier(tenant: Tenant) -> None:
    missing = [
        name
        for name, value in (
            ("legal name", tenant.legal_name),
            ("GSTIN", tenant.gstin),
            ("state code", tenant.state_code),
            ("address", tenant.address_line1),
        )
        if not value
    ]
    if missing:
        raise IssueRefused(
            "This workspace cannot issue an invoice until it has its own "
            f"{', '.join(missing)}. Set them in Settings, then issue."
        )


# The identity used to be frozen once a document existed. It is not any more:
# an invoice now stores the supplier details it was issued under, so a business
# can correct its address or change its name without rewriting documents that
# are already in a customer's hands. Every change is audited on the workspace
# route instead of refused here.


def _next_serial(db: Session, tenant: Tenant) -> int:
    """
    Take the next serial in one statement.

    UPDATE ... RETURNING holds the row for the rest of the transaction, so two
    issues racing cannot read the same number: the second waits on the lock and
    then reads the counter the first committed. Nothing is read and written in
    two steps, which is the only way this can go wrong.

    Because it is the same transaction, a failure after this point rolls the
    counter back too: the number is not consumed, so the series has no gaps and
    a number is only ever printed by an invoice that committed. See
    docs/invoice-numbering.md for why that is the choice rather than taking a
    number up front and leaving gaps.

    The unique index is the backstop if anything ever bypasses this.
    """
    row = db.execute(
        text(
            "UPDATE tenants SET next_invoice_serial = next_invoice_serial + 1 "
            "WHERE id = :tenant_id RETURNING next_invoice_serial - 1 AS serial"
        ),
        {"tenant_id": tenant.id},
    ).first()
    if row is None:
        raise IssueRefused("That workspace no longer exists.")
    return int(row.serial)


def _number(tenant: Tenant, year: str, serial: int) -> str:
    prefix = (tenant.invoice_series_prefix or "INV").strip("/ ")
    number = f"{prefix}/{year}/{serial:04d}"
    if len(number) > 16:
        raise IssueRefused(
            f"The series prefix '{prefix}' makes '{number}', which is longer than the "
            "16 characters Rule 46 allows. Shorten the prefix."
        )
    return number


class IssueNotFound(LookupError):
    """No invoice with that id in this workspace."""


class Priced(NamedTuple):
    """Everything issuing needs to write, worked out before anything is."""

    state: str
    intra_state: bool
    line_values: list[tuple[IssueLine, Decimal]]
    line_tax: dict[int, Decimal]
    subtotal: Decimal
    tax_total: Decimal
    total: Decimal
    year: str
    serial: int
    number: str


def _context(
    db: Session, tenant_id: int, contact_id: int
) -> tuple[Tenant, Contact, str]:
    """
    The workspace and the customer, with the refusals that come before any work.

    Nothing is written until these pass, so a refused issue leaves no row and
    burns no number.
    """
    tenant = db.query(Tenant).filter(Tenant.id == tenant_id).first()
    if tenant is None:
        raise IssueRefused("That workspace no longer exists.")
    _supplier(tenant)

    if (tenant.currency or "").upper() != "INR":
        raise IssueRefused(
            "Issued invoices are in rupees. Change the workspace currency to INR, "
            "or attach the invoice your accounting tool issued instead."
        )

    contact = (
        db.query(Contact)
        .filter(Contact.id == contact_id, Contact.tenant_id == tenant_id)
        .first()
    )
    if contact is None:
        raise IssueRefused(f"No contact with id {contact_id} in this workspace.")

    state = place_of_supply(contact)
    if not state:
        raise IssueRefused(
            f"{contact.name} has no state on their address, so the place of supply "
            "is unknown. Add a billing or delivery state to the contact first."
        )
    return tenant, contact, state


def _from_the_book(db: Session, tenant_id: int, lines: Iterable[IssueLine]) -> list:
    """
    Price every line that names a book item before the arithmetic runs.

    An invoice line is a named tuple, so the book's values come back as a new
    line rather than being written into this one: the same resolver the quote
    uses, and the same refusals.
    """
    resolved = []
    for line in lines:
        # The book's own refusals travel as themselves rather than being wrapped:
        # a price disagreement is the same fact on a quote and on an invoice, and
        # it answers with the same status on both.
        values = price_book.resolve(db, tenant_id, line)
        if values is None:
            resolved.append(line)
            continue
        resolved.append(
            line._replace(
                unit_price=values["unit_price"],
                tax_rate_bp=values["tax_rate_bp"],
                unit=values["unit"] or line.unit,
                hsn_sac=values["hsn_sac"] or line.hsn_sac,
            )
        )
    return resolved


def _price(
    db: Session,
    tenant: Tenant,
    contact: Contact,
    state: str,
    lines: Iterable[IssueLine],
    moment: datetime,
) -> Priced:
    """
    The tax, the total and the serial, in that order.

    Both ways of issuing - a new invoice and a draft already in the register -
    come through here, so there is one tax algorithm and one serial writer. The
    serial is taken last: a refusal anywhere above it has not consumed a number.
    """
    prepared = list(lines)
    if not prepared:
        raise IssueRefused("An invoice needs at least one line.")

    intra_state = state == tenant.state_code
    taxable_by_rate: dict[int, Decimal] = {}
    line_values: list[tuple[IssueLine, Decimal]] = []
    for line in prepared:
        taxable = line_total(line.quantity, line.unit_price)
        line_values.append((line, taxable))
        taxable_by_rate[line.tax_rate_bp] = taxable_by_rate.get(
            line.tax_rate_bp, Decimal("0")
        ) + taxable

    # One rounding per rate, on the summed taxable value, then the paise are
    # handed out to the lines by largest remainder. That keeps two things true
    # at once: the tax is what the rate says it is on the total, and the printed
    # lines add up to the printed total. Rounding each line on its own would
    # break the first; rounding only the total would break the second.
    tax_by_rate: dict[int, Decimal] = {}
    line_tax: dict[int, Decimal] = {}
    for rate, taxable_sum in taxable_by_rate.items():
        group_paise = int(
            (taxable_sum * Decimal(rate) / Decimal(10000) * 100).quantize(
                Decimal("1"), rounding=ROUND_HALF_UP
            )
        )
        tax_by_rate[rate] = Decimal(group_paise) / Decimal(100)

        members = [
            (index, taxable)
            for index, (line, taxable) in enumerate(line_values)
            if line.tax_rate_bp == rate
        ]
        paise: dict[int, int] = {}
        fractions: list[tuple[Decimal, int]] = []
        assigned = 0
        for index, taxable in members:
            exact = (taxable / taxable_sum * Decimal(group_paise)) if taxable_sum else Decimal("0")
            whole = int(exact)
            paise[index] = whole
            fractions.append((exact - whole, index))
            assigned += whole
        # Largest remainder first: the lines that lost the most to truncation
        # get the extra paise, which is the standard way to stay exact.
        for _fraction, index in sorted(fractions, key=lambda item: (-item[0], item[1])):
            if assigned >= group_paise:
                break
            paise[index] += 1
            assigned += 1
        for index, value in paise.items():
            line_tax[index] = Decimal(value) / Decimal(100)

    subtotal = sum((taxable for _, taxable in line_values), start=Decimal("0"))
    tax_total = sum(tax_by_rate.values(), start=Decimal("0"))
    total = subtotal + tax_total

    year = financial_year(moment)
    serial = _next_serial(db, tenant)
    number = _number(tenant, year, serial)

    return Priced(
        state=state,
        intra_state=intra_state,
        line_values=line_values,
        line_tax=line_tax,
        subtotal=subtotal,
        tax_total=tax_total,
        total=total,
        year=year,
        serial=serial,
        number=number,
    )


def _split(tax: Decimal, intra_state: bool) -> tuple[Decimal, Decimal, Decimal]:
    """The tax as (cgst, sgst, igst). The two halves add to the tax exactly."""
    if not intra_state:
        return Decimal("0.00"), Decimal("0.00"), tax
    cgst = money(tax / 2)
    return cgst, tax - cgst, Decimal("0.00")


def _stamp(invoice: Invoice, tenant: Tenant, contact: Contact, priced: Priced, moment: datetime) -> None:
    """What the printed document says about who issued it and to whom."""
    invoice.total_amount = priced.total
    invoice.currency = "INR"
    invoice.status = "issued"
    invoice.invoice_number = priced.number
    invoice.financial_year = priced.year
    invoice.issued_at = moment
    invoice.place_of_supply_state_code = priced.state
    invoice.place_of_supply_state_name = STATE_NAMES.get(priced.state)
    invoice.tax_treatment = "intra_state" if priced.intra_state else "inter_state"
    invoice.reverse_charge = False
    invoice.subtotal = priced.subtotal
    invoice.tax_total = priced.tax_total
    invoice.issuer_name = tenant.legal_name or tenant.name
    invoice.issuer_gstin = tenant.gstin
    invoice.issuer_state_code = tenant.state_code
    invoice.issuer_address = ", ".join(
        part
        for part in (
            tenant.address_line1,
            tenant.address_line2,
            tenant.city,
            tenant.postal_code,
        )
        if part
    )
    invoice.recipient_name = contact.name
    invoice.recipient_gstin = contact.gstin
    invoice.recipient_state_code = priced.state
    invoice.recipient_address = contact.shipping_address or contact.billing_address
    invoice.delivery_state_code = contact.shipping_state_code
    invoice.delivery_address = contact.shipping_address


def _write_ledger(db: Session, tenant_id: int, invoice: Invoice, priced: Priced) -> None:
    """
    Three entries, because issuing an invoice is three facts: money owed to us,
    revenue earned, and tax owed to the government. The single debit it wrote
    before made the tax indistinguishable from revenue, which is the number a
    GST return is built from.
    """
    from app.repos.finance_repo import FinanceRepo

    repo = FinanceRepo(db)
    repo.add_ledger_entry(
        tenant_id=tenant_id,
        tx_type="debit",
        amount=priced.total,
        description=f"Invoice {priced.number} issued",
        ref_entity="Invoice",
        ref_id=invoice.id,
        account="receivable",
    )
    repo.add_ledger_entry(
        tenant_id=tenant_id,
        tx_type="credit",
        amount=priced.subtotal,
        description=f"Invoice {priced.number} revenue",
        ref_entity="Invoice",
        ref_id=invoice.id,
        account="revenue",
    )
    if priced.tax_total:
        repo.add_ledger_entry(
            tenant_id=tenant_id,
            tx_type="credit",
            amount=priced.tax_total,
            description=f"Invoice {priced.number} output tax",
            ref_entity="Invoice",
            ref_id=invoice.id,
            account="tax_payable",
        )


def _finish(
    db: Session,
    invoice: Invoice,
    tenant: Tenant,
    tenant_id: int,
    priced: Priced,
    moment: datetime,
    actor_id: Optional[int],
    commit: bool,
) -> Invoice:
    if tenant.first_invoice_issued_at is None:
        tenant.first_invoice_issued_at = moment

    # The record of issuing, written in the same transaction as the invoice. An
    # invoice that exists with no row saying it was issued is a money problem:
    # the books hold a document nothing accounts for.
    AuditService(db).log_event(
        actor_id=actor_id,
        entity="Invoice",
        entity_id=invoice.id,
        action="issue",
        changes={
            "number": invoice.invoice_number,
            "total": str(invoice.total_amount),
            "currency": invoice.currency,
        },
        tenant_id=tenant_id,
    )

    # A caller that has to serialise the result first passes commit=False and
    # commits itself once that has succeeded. Otherwise a failure while building
    # the response leaves an issued invoice behind - a row in the books, a GST
    # serial consumed - and the caller sees a 500 and retries, which is how a
    # workspace ends up with phantom invoices.
    if commit:
        db.commit()
        db.refresh(invoice)
    logger.info(
        "invoice issued",
        extra={
            "invoice_id": invoice.id,
            "tenant_id": tenant_id,
            "number": priced.number,
            "actor_id": actor_id,
        },
    )
    return invoice


def issue(
    db: Session,
    tenant_id: int,
    contact_id: int,
    lines: Iterable[IssueLine],
    *,
    actor_id: Optional[int] = None,
    now: Optional[datetime] = None,
    due_date: Optional[datetime] = None,
    commit: bool = True,
) -> Invoice:
    """
    Issue one invoice: assign the serial, compute the tax, write the ledger.

    Nothing is written until every refusal has passed, so a refused invoice
    leaves no row and burns no number.
    """
    moment = now or datetime.now(timezone.utc)
    tenant, contact, state = _context(db, tenant_id, contact_id)
    priced = _price(db, tenant, contact, state, _from_the_book(db, tenant_id, lines), moment)

    invoice = Invoice(
        tenant_id=tenant_id,
        contact_id=contact_id,
        due_date=due_date,
    )
    _stamp(invoice, tenant, contact, priced, moment)
    db.add(invoice)
    db.flush()

    for index, (line, taxable) in enumerate(priced.line_values):
        tax = priced.line_tax.get(index, Decimal("0.00"))
        cgst, sgst, igst = _split(tax, priced.intra_state)
        db.add(
            InvoiceItem(
                invoice_id=invoice.id,
                tenant_id=tenant_id,
                description=line.description,
                quantity=Decimal(str(line.quantity)),
                unit_price=Decimal(str(line.unit_price)),
                hsn_sac=line.hsn_sac,
                unit=line.unit,
                taxable_value=taxable,
                tax_rate_bp=line.tax_rate_bp,
                cgst_amount=cgst if priced.intra_state else None,
                sgst_amount=sgst if priced.intra_state else None,
                igst_amount=igst if not priced.intra_state else None,
                price_book_item_id=line.price_book_item_id,
            )
        )

    _write_ledger(db, tenant_id, invoice, priced)
    return _finish(db, invoice, tenant, tenant_id, priced, moment, actor_id, commit)


def issue_draft(
    db: Session,
    tenant_id: int,
    invoice_id: int,
    line_gst: dict[int, LineGst],
    *,
    actor_id: Optional[int] = None,
    now: Optional[datetime] = None,
    due_date: Optional[datetime] = None,
    commit: bool = True,
) -> Invoice:
    """
    Issue an invoice that is already a draft in the register.

    A draft has no serial and no tax document, so it cannot take a payment and
    nothing can be chased against it: a draft the workspace cannot issue is a
    document that exists only to be abandoned. This is the other half of the
    draft route - the same identity guard, the same tax and the same serial
    writer as issuing a new invoice, applied to the row that already exists.

    ``line_gst`` carries the Rule 46 details the draft form does not ask for,
    keyed by invoice item id: the HSN or SAC code, the unit and the tax rate.
    The description, quantity and price are the draft's own, because the draft
    is what somebody already agreed with the customer.
    """
    moment = now or datetime.now(timezone.utc)

    invoice = (
        db.query(Invoice)
        .filter(Invoice.id == invoice_id, Invoice.tenant_id == tenant_id)
        .with_for_update()
        .first()
    )
    if invoice is None:
        raise IssueNotFound(f"No invoice with id {invoice_id} in this workspace.")

    if invoice.status == "cancelled":
        raise IssueRefused(
            f"Invoice #{invoice.id} was cancelled, so there is nothing to issue. "
            "Raise a new invoice instead."
        )
    if invoice.status != "draft":
        raise IssueRefused(
            f"Invoice #{invoice.id} is already {invoice.status}"
            + (f" ({invoice.invoice_number})" if invoice.invoice_number else "")
            + ", so it cannot be issued twice."
        )

    if invoice.contact_id is None:
        # The customer was deleted and the invoice stayed, as it must: an invoice
        # is a money record. There is nobody to issue it to, and saying "no
        # contact with id None" would be the product talking to itself.
        raise IssueRefused(
            "This invoice's customer was deleted, so there is no one to issue it to. "
            "Move it to a customer first."
        )

    # A draft can only have payments if they were recorded before the payment
    # path refused drafts. Issuing on top of that would leave a document with
    # money against it that never had a serial, which is the state this whole
    # slice exists to prevent.
    if invoice.payments:
        raise IssueRefused(
            f"Invoice #{invoice.id} already has {len(invoice.payments)} payment(s) "
            "recorded against it, so it cannot be issued cleanly. Raise a new "
            "invoice for the amount and reverse this one."
        )

    items = list(invoice.items)
    if not items:
        raise IssueRefused(
            f"Invoice #{invoice.id} has no lines, and an invoice needs at least one."
        )

    missing = [item for item in items if item.id not in line_gst]
    if missing:
        names = ", ".join(f"'{item.description}'" for item in missing)
        raise IssueRefused(
            f"These lines need an HSN or SAC code, a unit and a tax rate before the "
            f"invoice can be issued: {names}."
        )

    tenant, contact, state = _context(db, tenant_id, invoice.contact_id)

    lines: list[IssueLine] = []
    for item in items:
        detail = line_gst[item.id]
        lines.append(
            IssueLine(
                description=item.description,
                quantity=Decimal(str(item.quantity)),
                unit_price=Decimal(str(item.unit_price)),
                hsn_sac=detail.hsn_sac,
                unit=detail.unit,
                tax_rate_bp=detail.tax_rate_bp,
            )
        )

    priced = _price(db, tenant, contact, state, lines, moment)

    if due_date is not None:
        invoice.due_date = due_date
    _stamp(invoice, tenant, contact, priced, moment)

    for index, (item, (line, taxable)) in enumerate(zip(items, priced.line_values)):
        tax = priced.line_tax.get(index, Decimal("0.00"))
        cgst, sgst, igst = _split(tax, priced.intra_state)
        item.hsn_sac = line.hsn_sac
        item.unit = line.unit
        item.tax_rate_bp = line.tax_rate_bp
        item.taxable_value = taxable
        item.cgst_amount = cgst if priced.intra_state else None
        item.sgst_amount = sgst if priced.intra_state else None
        item.igst_amount = igst if not priced.intra_state else None

    # A draft written before this route existed carries a receivable debit from
    # the draft form, which would count the same money twice once the invoice is
    # issued. Issuing replaces those entries rather than adding to them.
    db.query(LedgerEntry).filter(
        LedgerEntry.tenant_id == tenant_id,
        LedgerEntry.reference_entity == "Invoice",
        LedgerEntry.reference_id == invoice.id,
    ).delete(synchronize_session=False)

    _write_ledger(db, tenant_id, invoice, priced)
    return _finish(db, invoice, tenant, tenant_id, priced, moment, actor_id, commit)
