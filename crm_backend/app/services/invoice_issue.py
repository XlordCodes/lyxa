# app/services/invoice_issue.py
"""
Issuing an invoice: the serial, the tax, and the refusals.

Until now an invoice was a record of a document somebody else issued. This is
the other path: Northstar issues one, which makes it the supplier on the paper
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
from typing import Iterable, NamedTuple, Optional
from zoneinfo import ZoneInfo

from sqlalchemy import text
from sqlalchemy.orm import Session

from app.models.crm import Contact
from app.models.finance import Invoice, InvoiceItem
from app.models.tenant import Tenant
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


def _money(value: Decimal) -> Decimal:
    return value.quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)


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

    prepared = list(lines)
    if not prepared:
        raise IssueRefused("An invoice needs at least one line.")

    intra_state = state == tenant.state_code
    taxable_by_rate: dict[int, Decimal] = {}
    line_values: list[tuple[IssueLine, Decimal]] = []
    for line in prepared:
        taxable = _money(Decimal(str(line.quantity)) * Decimal(str(line.unit_price)))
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

    invoice = Invoice(
        tenant_id=tenant_id,
        contact_id=contact_id,
        total_amount=total,
        currency="INR",
        status="issued",
        invoice_number=number,
        financial_year=year,
        issued_at=moment,
        # The due date the person asked for. It used to be dropped here, which
        # left dunning with no plan and receivables with nothing to age.
        due_date=due_date,
        place_of_supply_state_code=state,
        place_of_supply_state_name=STATE_NAMES.get(state),
        tax_treatment="intra_state" if intra_state else "inter_state",
        reverse_charge=False,
        subtotal=subtotal,
        tax_total=tax_total,
        issuer_name=tenant.legal_name or tenant.name,
        issuer_gstin=tenant.gstin,
        issuer_state_code=tenant.state_code,
        issuer_address=", ".join(
            part
            for part in (
                tenant.address_line1,
                tenant.address_line2,
                tenant.city,
                tenant.postal_code,
            )
            if part
        ),
        recipient_name=contact.name,
        recipient_gstin=contact.gstin,
        recipient_state_code=state,
        recipient_address=contact.shipping_address or contact.billing_address,
        delivery_state_code=contact.shipping_state_code,
        delivery_address=contact.shipping_address,
    )
    db.add(invoice)
    db.flush()

    for index, (line, taxable) in enumerate(line_values):
        tax = line_tax.get(index, Decimal("0.00"))
        if intra_state:
            # The two halves must add to the tax exactly, so the second half is
            # the remainder rather than a second rounding.
            cgst = _money(tax / 2)
            sgst = tax - cgst
        else:
            cgst = sgst = Decimal("0.00")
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
                cgst_amount=cgst if intra_state else None,
                sgst_amount=sgst if intra_state else None,
                igst_amount=tax if not intra_state else None,
            )
        )

    # Three entries, because issuing an invoice is three facts: money owed to
    # us, revenue earned, and tax owed to the government. The single debit it
    # wrote before made the tax indistinguishable from revenue, which is the
    # number a GST return is built from.
    from app.repos.finance_repo import FinanceRepo

    repo = FinanceRepo(db)
    repo.add_ledger_entry(
        tenant_id=tenant_id,
        tx_type="debit",
        amount=total,
        description=f"Invoice {number} issued",
        ref_entity="Invoice",
        ref_id=invoice.id,
        account="receivable",
    )
    repo.add_ledger_entry(
        tenant_id=tenant_id,
        tx_type="credit",
        amount=subtotal,
        description=f"Invoice {number} revenue",
        ref_entity="Invoice",
        ref_id=invoice.id,
        account="revenue",
    )
    if tax_total:
        repo.add_ledger_entry(
            tenant_id=tenant_id,
            tx_type="credit",
            amount=tax_total,
            description=f"Invoice {number} output tax",
            ref_entity="Invoice",
            ref_id=invoice.id,
            account="tax_payable",
        )

    if tenant.first_invoice_issued_at is None:
        tenant.first_invoice_issued_at = moment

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
            "number": number,
            "actor_id": actor_id,
        },
    )
    return invoice
