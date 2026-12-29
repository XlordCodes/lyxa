# app/services/finance_service.py
"""
Module: Finance Service
Context: Pod B - Business Logic Layer.

Orchestrates the flow of financial data.
Responsible for:
1. Validating business rules (e.g. overpayment checks).
2. Calculating totals.
3. Coordinating atomic updates (Invoice + Payment + Ledger).
"""

from app.core.errors import Refusal
import logging
from datetime import datetime, timezone
from decimal import Decimal
from typing import List, Optional
from fastapi import HTTPException, status
from sqlalchemy.orm import Session
from sqlalchemy.exc import IntegrityError, SQLAlchemyError

from app.core import invoice_status
from app.schemas.finance import InvoiceCreate, PaymentCreate
from app.repos.finance_repo import FinanceRepo
from app.models.finance import CreditNote, Invoice
from app.models.tenant import Tenant
from app.services.audit_service import AuditService
from app.services.money import invoice_outstanding, new_document_currency
from app.core.money import money, sum_lines

logger = logging.getLogger(__name__)

class FinanceService:
    def __init__(self, db: Session):
        self.db = db
        self.repo = FinanceRepo(db)

    def contact_in_workspace(self, tenant_id: int, contact_id: int) -> bool:
        """Whether this workspace has that contact. Asked before we write."""
        from app.models.crm import Contact

        return (
            self.db.query(Contact.id)
            .filter(Contact.id == contact_id, Contact.tenant_id == tenant_id)
            .first()
            is not None
        )

    def create_invoice(
        self, tenant_id: int, schema: InvoiceCreate, actor_id: int | None = None
    ) -> Invoice:
        """
        Calculates totals and persists the draft atomically, and records it.

        A draft is not money, but it is a document somebody typed into the
        product, and until now it left no row in the trail at all. The write is
        recorded like any other: who made it, for which contact, for how much.
        """
        # 0. An invoice with no code of its own is issued in the workspace's
        # currency. The invoice keeps that code from here on: once issued, its
        # currency is part of the document and changing the workspace default
        # must not relabel it.
        if not schema.currency:
            # One resolver answers this for every new document, so the invoice,
            # the quote and the deal cannot disagree about the fallback.
            schema = schema.model_copy(
                update={"currency": new_document_currency(self.db, tenant_id)}
            )

        # 1. Calculate Total Amount
        # We compute this on the backend to prevent frontend tampering
        # CRITICAL: Use Decimal("0") as start to prevent float arithmetic
        # The same rule the issuer applies, so the number on the draft is the
        # number the issued invoice will carry. Adding unrounded line values
        # disagreed by a paisa on a fractional quantity.
        total = sum_lines(schema.items)
        
        # 1a. A contact that is not in this workspace is the caller's mistake,
        # and saying so is the honest answer. Left to the foreign key, it
        # surfaced as a 500 about our own failure.
        if not self.contact_in_workspace(tenant_id, schema.contact_id):
            raise Refusal(
                f"No contact with id {schema.contact_id} in this workspace."
            )

        try:
            # 2. Persist Invoice (Flush only, ID generated)
            invoice = self.repo.create_invoice(tenant_id, schema, total)
            
            # 3. No ledger entry. This route writes a draft, and a draft is not
            # money: it has no serial and no tax document, so it can take no
            # payment and nothing can be chased against it. Debiting receivables
            # here put a receivable in the books for every form somebody started
            # and abandoned, and issuing the draft then debited it a second time.
            # The ledger is written when an invoice is issued, by
            # app/services/invoice_issue.py, which is the only thing that turns a
            # draft into a document.

            # 4. The row goes in before the commit. Written after it, the row
            # would be rolled back with the request's session and the invoice
            # would exist with no trace of who created it.
            from app.services.audit_service import AuditService

            AuditService(self.db).log_event(
                actor_id=actor_id,
                entity="Invoice",
                entity_id=invoice.id,
                action="create",
                changes={
                    "status": {"old": None, "new": invoice.status},
                    "total_amount": {"old": None, "new": str(total)},
                    "contact_id": {"old": None, "new": schema.contact_id},
                    "currency": {"old": None, "new": invoice.currency},
                },
                meta={"contact_id": schema.contact_id},
                tenant_id=tenant_id,
            )

            # 5. Atomic Commit
            self.db.commit()
            self.db.refresh(invoice)
            
            logger.info(f"Created Invoice {invoice.id} for Tenant {tenant_id} (Total: {total})")
            return invoice

        except SQLAlchemyError as e:
            self.db.rollback()
            logger.error(f"Database error creating invoice: {e}")
            raise HTTPException(status_code=status.HTTP_500_INTERNAL_SERVER_ERROR, detail="Transaction failed")
        except Exception as e:
            self.db.rollback()
            logger.error(f"Unexpected error creating invoice: {e}")
            raise HTTPException(status_code=status.HTTP_500_INTERNAL_SERVER_ERROR, detail="System error")

    def _with_contact_names(self, invoices: List[Invoice]) -> List[Invoice]:
        """
        Attach each invoice's contact name, and the number a send would use.

        An invoice whose customer has been deleted keeps the name it was issued
        under in recipient_name, and that is the name to show: the register must
        not print a blank where the money came from.
        """
        from app.models.crm import Contact

        ids = {inv.contact_id for inv in invoices if inv.contact_id}
        rows = {}
        if ids:
            rows = {
                row.id: row
                for row in self.db.query(
                    Contact.id, Contact.name, Contact.phone, Contact.whatsapp_state
                )
                .filter(Contact.id.in_(ids), Contact.tenant_id == invoices[0].tenant_id)
                .all()
            }
        for inv in invoices:
            contact = rows.get(inv.contact_id)
            inv.contact_name = (contact.name if contact else None) or inv.recipient_name
            # The send dialog reads these two to warn before it tries. Null when
            # the customer is gone or has no number, which is a different answer
            # from "not on WhatsApp" and is shown as no warning.
            inv.contact_phone = contact.phone if contact else None
            inv.contact_whatsapp_state = contact.whatsapp_state if contact else None
        return invoices

    def get_invoice(self, tenant_id: int, invoice_id: int) -> Invoice:
        """
        Retrieves an invoice or raises 404.
        """
        invoice = self.repo.get_invoice(invoice_id, tenant_id)
        if not invoice:
            raise HTTPException(status_code=404, detail="Invoice not found")
        return self._with_contact_names([invoice])[0]

    def reassign_invoice(
        self, tenant_id: int, invoice_id: int, contact_id: int, actor_id: Optional[int] = None
    ):
        """
        Move an invoice to another customer in the same workspace.

        The customer delete refuses while invoices are in their name and tells
        the person to reassign them - and there was no way to do that, so the
        sentence pointed at a door that was not there. This is the door. The
        serial, the amounts and the payments stay with the invoice; only whose
        it is changes, and the trail says so.
        """
        from app.models.crm import Contact
        from app.models.finance import Invoice

        invoice = (
            self.db.query(Invoice)
            .filter(Invoice.id == invoice_id, Invoice.tenant_id == tenant_id)
            .first()
        )
        if invoice is None:
            return None
        if invoice.cancelled_at is not None:
            raise Refusal(
                "This invoice was voided, and a voided invoice stays with the customer "
                "it was voided for."
            )
        contact = (
            self.db.query(Contact)
            .filter(Contact.id == contact_id, Contact.tenant_id == tenant_id)
            .first()
        )
        if contact is None:
            # Another workspace's customer answers like one that never existed.
            raise Refusal("No such customer in this workspace.")
        before = invoice.contact_id
        if before == contact.id:
            raise Refusal("This invoice already belongs to that customer.")
        invoice.contact_id = contact.id
        AuditService(self.db).log_event(
            actor_id=actor_id,
            entity="Invoice",
            entity_id=invoice.id,
            action="reassign",
            changes={"contact_id": {"old": before, "new": contact.id}},
            tenant_id=tenant_id,
        )
        self.db.commit()
        self.db.refresh(invoice)
        return invoice

    def void_invoice(
        self, tenant_id: int, invoice_id: int, *, reason: str, actor_id: Optional[int] = None
    ) -> Invoice:
        """
        Void an invoice we issued, keeping its serial.

        A wrongly issued invoice cannot simply disappear: the serial was issued
        under a rule that numbers stay unique and consecutive, and a number that
        vanishes from the register is worse than one that is marked cancelled.
        So the row keeps its number, records when and why it was voided, and the
        tax summary stops counting it.

        Refused, with the reason, in three cases:
        - an invoice we did not issue, because this product never owned its
          number and voiding it would say nothing true about anybody's document;
        - one already voided, so a retry is a sentence rather than a second
          timestamp;
        - one with money against it, because refunds are not in this build and
          voiding an invoice somebody paid is a refund with extra steps.
        """
        invoice = self.repo.get_invoice(invoice_id, tenant_id)
        if invoice is None:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Invoice not found.")

        if invoice.invoice_number is None:
            # Two different invoices land here and they used to get one sentence,
            # the wrong one for the common case: an invoice carrying somebody
            # else's document has nothing of ours to void, and a draft made in
            # the app has nothing to void because it was never issued. Saying the
            # first when it is the second is a refusal that describes a document
            # the person never made.
            if invoice.document_file_id is not None or invoice.document_issuer:
                raise Refusal(
                    "That invoice carries a document your accounting tool issued, so there is "
                    "no serial of ours to void. Cancel it in that tool instead."
                )
            raise Refusal(
                "This invoice has no serial yet, because it was never issued: it is still a "
                "draft. There is nothing to void. Delete the draft instead."
            )
        if invoice.cancelled_at is not None:
            raise Refusal(f"Invoice {invoice.invoice_number} is already voided.")
        if invoice.payments:
            raise Refusal(
                f"Invoice {invoice.invoice_number} has {len(invoice.payments)} payment(s) against it. "
                "Refunds are not in this build, so a paid invoice cannot be voided here."
            )

        invoice.cancelled_at = datetime.now(timezone.utc)
        invoice.void_reason = reason.strip()[:200]
        invoice.status = "cancelled"
        AuditService(self.db).log_event(
            actor_id=actor_id,
            entity="Invoice",
            entity_id=invoice.id,
            action="update",
            changes={
                "status": {"old": "issued", "new": "cancelled"},
                "void_reason": {"old": None, "new": invoice.void_reason},
            },
            tenant_id=tenant_id,
        )
        self.db.commit()
        self.db.refresh(invoice)
        return invoice

    def credit_invoice(
        self,
        tenant_id: int,
        invoice_id: int,
        *,
        amount: Decimal,
        reason: str,
        actor_id: Optional[int] = None,
    ) -> Invoice:
        """
        Take money off an invoice that has already been issued.

        This is the third thing a workspace can do to a charge, and the one it
        was missing. Voiding erases the whole invoice; a payment reduces the
        balance by saying money arrived. Neither can say "400 less, because the
        customer returned one of them", which is what a credit note says.

        The invoice itself does not change: it is a document the customer holds,
        and its total stays what they were quoted. What changes is what is still
        owed, which is now total minus payments minus credits, in one place
        (app/services/money.py) instead of the two copies that disagreed.

        Refused, with the reason, when:
        - the invoice was never issued, because a draft is edited rather than
          credited - there is no charge to take anything off;
        - it was voided, because voiding already says the charge is gone;
        - the amount is not positive, or is more than is left on the invoice,
          because a credit larger than the debt is a refund, and refunds are not
          in this build.
        """
        invoice = self.repo.get_invoice(invoice_id, tenant_id)
        if invoice is None:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Invoice not found.")

        if invoice.cancelled_at is not None:
            raise Refusal(
                "This invoice is voided, so there is nothing left to credit. Voiding already "
                "took the whole charge off the books."
            )
        if invoice.invoice_number is None and invoice.document_file_id is None and not invoice.document_issuer:
            raise Refusal(
                "This invoice was never issued - it is still a draft. Edit the draft instead of "
                "crediting it."
            )

        amount = Decimal(str(amount))
        if amount <= 0:
            raise Refusal("A credit note takes money off, so its amount has to be more than zero.")

        outstanding = invoice_outstanding(invoice)
        if amount > outstanding:
            raise Refusal(
                f"Only {outstanding} is left on invoice {invoice.invoice_number or invoice.id}. "
                "A credit larger than what is owed would be a refund, and refunds are not in "
                "this build."
            )

        # The note is part of the document it credits, so it is written in that
        # document's currency rather than whatever the workspace says today.
        currency = invoice.currency or new_document_currency(self.db, tenant_id)
        number = f"CN-{invoice.invoice_number or invoice.id}/{len(invoice.credit_notes) + 1}"
        note = CreditNote(
            tenant_id=tenant_id,
            invoice_id=invoice.id,
            number=number,
            amount=amount,
            currency=currency,
            reason=reason.strip()[:200],
            created_by=actor_id,
        )
        self.db.add(note)
        self.db.flush()

        self._write_credit_ledger(tenant_id, invoice, note)

        AuditService(self.db).log_event(
            actor_id=actor_id,
            entity="Invoice",
            entity_id=invoice.id,
            action="credit",
            changes={
                "credit_note": {"old": None, "new": number},
                "amount": {"old": None, "new": str(amount)},
            },
            tenant_id=tenant_id,
        )
        self.db.commit()
        self.db.refresh(invoice)
        return invoice

    def _write_credit_ledger(self, tenant_id: int, invoice: Invoice, note: CreditNote) -> None:
        """
        Reverse the mix the invoice was posted in.

        Issuing an invoice debits receivable and credits revenue and tax payable.
        A credit note walks the same three accounts backwards, and it splits the
        amount in the proportions the invoice was priced in rather than guessing:
        crediting a taxed invoice as pure revenue would leave the tax summary
        saying the workspace collected tax it has since given back.
        """
        total = Decimal(str(invoice.total_amount))
        subtotal = Decimal(str(invoice.subtotal)) if invoice.subtotal is not None else None
        revenue_share = note.amount
        if subtotal is not None and total > 0:
            # Rounded by the shared rule, not by a copy of it: the amount that
            # lands in the ledger is an amount like any other.
            revenue_share = money(note.amount * subtotal / total)
            if revenue_share > note.amount:
                revenue_share = note.amount
        tax_share = note.amount - revenue_share

        self.repo.add_ledger_entry(
            tenant_id=tenant_id,
            tx_type="credit",
            amount=note.amount,
            description=f"Credit note {note.number} receivable",
            ref_entity="CreditNote",
            ref_id=note.id,
            account="receivable",
        )
        self.repo.add_ledger_entry(
            tenant_id=tenant_id,
            tx_type="debit",
            amount=revenue_share,
            description=f"Credit note {note.number} revenue",
            ref_entity="CreditNote",
            ref_id=note.id,
            account="revenue",
        )
        if tax_share > 0:
            self.repo.add_ledger_entry(
                tenant_id=tenant_id,
                tx_type="debit",
                amount=tax_share,
                description=f"Credit note {note.number} output tax",
                ref_entity="CreditNote",
                ref_id=note.id,
                account="tax_payable",
            )

    def attach_document(
        self, tenant_id: int, invoice_id: int, *, file_id: int, issuer: str, number: str, document_date
    ) -> Invoice:
        """
        Record the invoice the workspace's accounting tool issued.

        The file has to be one this workspace uploaded: a file id from another
        workspace is refused rather than attached, because a download is scoped
        to the workspace and a dangling reference would be a 404 nobody could
        explain.
        """
        from app.models.stored_file import StoredFile

        stored = (
            self.db.query(StoredFile)
            .filter(StoredFile.id == file_id, StoredFile.tenant_id == tenant_id)
            .first()
        )
        if stored is None:
            raise HTTPException(status_code=404, detail="That file is not in this workspace.")

        invoice = self.repo.get_invoice(invoice_id, tenant_id)
        if not invoice:
            raise HTTPException(status_code=404, detail="Invoice not found")

        # One invoice, one number. An invoice we issued already has a serial of
        # ours; attaching somebody else's document to it would leave a record
        # quoting two, and the buyer holding the one we did not issue.
        if invoice.invoice_number is not None:
            raise Refusal(
                f"Invoice {invoice.invoice_number} was issued by this workspace, so it already "
                "has a number. An attached document is for an invoice your accounting tool issued."
            )

        invoice.document_file_id = stored.id
        invoice.document_issuer = issuer.strip()
        invoice.document_number = number.strip()
        invoice.document_date = document_date
        self.db.commit()
        self.db.refresh(invoice)
        return self._with_contact_names([invoice])[0]

    def list_invoices(self, tenant_id: int, skip: int = 0, limit: int = 100) -> List[Invoice]:
        """A page of the workspace's invoices, with each customer's name filled in."""
        return self._with_contact_names(self.repo.list_invoices(tenant_id, skip, limit))

    def count_invoices(self, tenant_id: int) -> int:
        """Number of invoices in the workspace, for the list's total."""
        return self.repo.count_invoices(tenant_id)

    def delete_draft(
        self, tenant_id: int, invoice_id: int, *, actor_id: Optional[int] = None
    ) -> None:
        """
        Delete a draft that was never issued.

        An issued invoice is a financial record and is never deleted: it keeps its
        serial and is voided instead. A draft is not: it has no serial, no tax
        document, cannot take a payment, and until now it could not be removed
        either, so a draft made by mistake sat in the register forever.

        Refused, with the reason, for anything that is not a plain draft: an
        issued invoice, one carrying a document somebody else issued, one with
        money against it, and one already cancelled.
        """
        from app.models.finance import LedgerEntry

        invoice = self.repo.get_invoice(invoice_id, tenant_id)
        if invoice is None:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Invoice not found.")

        if invoice.invoice_number is not None:
            raise Refusal(
                f"Invoice {invoice.invoice_number} was issued, and an issued invoice is a "
                "financial record: it is voided, never deleted."
            )
        if invoice.document_file_id is not None or invoice.document_issuer:
            raise Refusal(
                "That draft carries a document your accounting tool issued, so it is the "
                "record of that document. Delete it in that tool instead."
            )
        if invoice.payments:
            raise Refusal(
                f"This draft has {len(invoice.payments)} payment(s) against it, so it is not "
                "an empty draft. Move the money first."
            )
        if invoice.cancelled_at is not None:
            raise Refusal(
                "This draft was cancelled, which is a record of a decision. It stays."
            )

        AuditService(self.db).log_event(
            actor_id=actor_id,
            entity="Invoice",
            entity_id=invoice.id,
            action="delete_draft",
            changes={
                "contact_id": {"old": invoice.contact_id, "new": None},
                "total_amount": {"old": str(invoice.total_amount), "new": None},
            },
            tenant_id=tenant_id,
        )
        # A draft written before drafts stopped writing a ledger entry carries one
        # of its own. It goes with the draft; nothing else references it.
        self.db.query(LedgerEntry).filter(
            LedgerEntry.tenant_id == tenant_id,
            LedgerEntry.reference_entity == "Invoice",
            LedgerEntry.reference_id == invoice.id,
        ).delete(synchronize_session=False)
        self.db.delete(invoice)
        self.db.commit()

    def process_payment(self, tenant_id: int, schema: PaymentCreate) -> Invoice:
        """
        Records a payment, updates invoice status, and logs to ledger.
        Atomic operation with row-level locking to prevent race conditions.
        
        SECURITY FEATURES:
        - Pessimistic locking (SELECT FOR UPDATE) prevents concurrent payment processing
        - Overpayment validation prevents collecting more than owed
        - Decimal arithmetic prevents floating-point rounding errors
        """
        try:
            # 1. Verify Invoice Exists (WITH ROW LOCK)
            # CRITICAL: Use get_invoice_for_update to prevent race conditions
            invoice = self.repo.get_invoice_for_update(schema.invoice_id, tenant_id)
            if not invoice:
                raise HTTPException(status_code=404, detail="Invoice not found")

            if invoice.status == invoice_status.CANCELLED:
                raise HTTPException(status_code=400, detail="Cannot pay a cancelled invoice")

            # A draft has not been issued: no number, no tax document, nothing in
            # the register. Money recorded against it would settle a document that
            # does not exist, and the status writer would flip the draft straight
            # to part-paid, which puts a never-issued invoice on the receivables
            # board with a serial no customer ever saw.
            if invoice.status == invoice_status.DRAFT:
                raise HTTPException(
                    status_code=400,
                    detail="Cannot record a payment against a draft invoice. Issue it first.",
                )



            # 1b. Idempotency. The invoice row is locked above, so a second
            # delivery of the same payment waits here instead of racing. The
            # provider's reference is the key, and a repeat is a no-op that
            # returns the invoice: a client that never saw the first answer
            # must not be told its payment failed, and must not be charged
            # twice. This runs before the overpayment check, because a retry of
            # an accepted payment is not an overpayment.
            if schema.reference_id:
                existing = self.repo.get_payment_by_reference(tenant_id, schema.reference_id)
                if existing is not None:
                    logger.info(
                        f"Duplicate payment reference {schema.reference_id}; "
                        f"keeping payment {existing.id} for invoice {existing.invoice_id}."
                    )
                    return self.repo.get_invoice(existing.invoice_id, tenant_id)

            # 2. Calculate Current Balance (BEFORE new payment)
            # CRITICAL: Use Decimal arithmetic to prevent float errors
            # What is left to pay, from the one place that knows: the total,
            # less payments, less credit notes. This used to subtract payments
            # only, so a credited invoice would have accepted an overpayment.
            remaining_balance = invoice_outstanding(invoice)
            
            # 3. Overpayment Validation
            # CRITICAL: Prevent collecting more than owed
            payment_amount = Decimal(str(schema.amount))
            if payment_amount > remaining_balance:
                raise HTTPException(
                    status_code=status.HTTP_400_BAD_REQUEST,
                    detail=f"Payment amount {schema.amount} exceeds remaining balance {remaining_balance}"
                )

            # 4. Record the Payment (Flush only)
            payment = self.repo.record_payment(tenant_id, schema)

            # 5. Where the invoice stands after this payment. What is left is
            # the balance the check above used, less what just arrived - the
            # same rule as everywhere else, so a credited invoice reaches
            # "paid" when the credit and the payment together cover it rather
            # than waiting for money nobody owes.
            outstanding_after = remaining_balance - payment_amount

            # 6. Update Status Logic
            new_status = invoice.status
            if outstanding_after <= 0:
                new_status = "paid"
            elif outstanding_after < Decimal(str(invoice.total_amount)):
                new_status = "partial"
            
            if new_status != invoice.status:
                self.repo.update_status(invoice.id, tenant_id, new_status)

            # 5. Ledger Entry (Credit Cash/Bank) - Flush only
            # Tracks that money has been received
            self.repo.add_ledger_entry(
                tenant_id=tenant_id,
                tx_type="credit",
                amount=schema.amount,
                description=f"Payment for Invoice #{invoice.id} via {schema.method}",
                ref_entity="Payment",
                ref_id=payment.id
            )

            # 6. Atomic Commit
            self.db.commit()

            # Refresh invoice to return latest state (including the new payment status)
            self.db.refresh(invoice)
            
            logger.info(f"Processed Payment {payment.id} for Invoice {invoice.id}. Status: {new_status}")
            return invoice

        except IntegrityError:
            # The unique index on (tenant_id, reference_id) is the real guard:
            # two deliveries raced past the lookup in step 1b, or the flush
            # inside record_payment hit it first. Either way the winner is the
            # payment that exists, and this delivery is a no-op.
            self.db.rollback()
            existing = (
                self.repo.get_payment_by_reference(tenant_id, schema.reference_id)
                if schema.reference_id
                else None
            )
            if existing is None:
                logger.error("Integrity error recording a payment with no duplicate reference", exc_info=True)
                raise HTTPException(
                    status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
                    detail="Transaction failed",
                )
            logger.info(
                f"Concurrent duplicate payment reference {schema.reference_id}; "
                f"keeping payment {existing.id}."
            )
            return self.repo.get_invoice(existing.invoice_id, tenant_id)
        except SQLAlchemyError as e:
            self.db.rollback()
            logger.error(f"Database error processing payment: {e}", exc_info=True)
            raise HTTPException(status_code=status.HTTP_500_INTERNAL_SERVER_ERROR, detail="Transaction failed")
        except HTTPException as e:
            # CRITICAL: Re-raise HTTPExceptions (like overpayment errors) without wrapping them
            # This ensures 400 errors are returned correctly instead of becoming 500
            self.db.rollback()
            logger.info(f"Payment validation failed: {e.detail}")
            raise
        except Exception as e:
            self.db.rollback()
            logger.error(f"Unexpected error processing payment: {e}", exc_info=True)
            raise HTTPException(status_code=status.HTTP_500_INTERNAL_SERVER_ERROR, detail="System error")