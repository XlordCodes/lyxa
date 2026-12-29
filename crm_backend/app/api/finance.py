# app/api/finance.py
"""
Module: Finance API Router
Context: Pod B - Business Logic.

Exposes REST endpoints for Invoicing and Payments.
Delegates logic to FinanceService (Double-Entry Bookkeeping).
"""

import logging
from datetime import datetime, timezone
from typing import List, Optional, Union

from pydantic import ValidationError
from fastapi import APIRouter, Depends, Header, HTTPException, Query, Response, status
from sqlalchemy.orm import Session

# --- Core Imports ---
from app.database import get_db
from app.core.errors import Refusal, internal_error
from app.core.phones import PhoneRefused, mobile_phone
from app.core.reauth import CONFIRM_HEADER, require_password
from app.models.auth import User
from app.models.finance import Invoice, InvoiceHistory
from app.core.permissions import require_member, require_viewer

# --- Domain Imports ---
# FIX: Use InvoiceResponse to match your actual schema file
from pydantic import BaseModel
from app.schemas.finance import (
    CreditNoteIn,
    GstRateRow,
    InvoiceEmailIn,
    InvoiceEmailedOut,
    InvoiceVoidIn,
    GstSupplierOut,
    GstSummaryOut,
    InvoiceCreate,
    InvoiceIssueDraftIn,
    InvoiceIssueIn,
    InvoiceDocumentIn,
    InvoiceDocumentSendIn,
    InvoiceDocumentSent,
    InvoiceCustomerIn,
    InvoiceResponse,
    PaymentCreate,
    InvoiceSummaryResponse,
    invoice_view,
)
from app.api.pagination import set_total
from app.services import file_store, price_book
from app.services.email_service import EmailSuppressed
from app.services.channel_credentials import CredentialsNotConfigured, whatsapp_credentials
from app.services.finance_service import FinanceService
from app.services import gst_summary, invoice_email, invoice_issue
from app.services import send_quota, send_throttle
from app.services.idempotency import IdempotencyConflict, complete, release, reserve
from app.services.whatsapp_gate import (
    note_the_number,
    note_the_number_on,
    require_consent,
    require_open_window,
    send_refusal,
)

# Initialize Router
router = APIRouter()
logger = logging.getLogger(__name__)

# --- Dependency Injection ---

def get_service(db: Session = Depends(get_db)) -> FinanceService:
    """
    Factory to create FinanceService with current DB session.
    """
    return FinanceService(db)

# --- Endpoints ---

@router.post("/invoices", response_model=InvoiceResponse, status_code=status.HTTP_201_CREATED)
def create_invoice(
    invoice_in: InvoiceCreate,
    service: FinanceService = Depends(get_service),
    current_user: User = Depends(require_member())
):
    """
    Create an Invoice (and automatically create the Ledger Entry).
    """
    try:
        return service.create_invoice(
            tenant_id=current_user.tenant_id,
            schema=invoice_in,
            actor_id=current_user.id,
        )
    except ValueError as e:
        # A contact id that is not ours is a request to fix, not a failure to
        # report as ours.
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(e))

def _checked_lines(lines):
    """
    A line carries its own HSN code and unit, or names a book item that has them.

    Checked here rather than in the schema because the rule needs both fields at
    once: either is fine alone only when the other comes from the book.
    """
    for line in lines:
        if line.price_book_item_id is None and (not line.hsn_sac or not line.unit):
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
                detail="A line needs an HSN code and a unit, or a price book item that has them.",
            )
    return lines


@router.post("/invoices/issue", response_model=InvoiceResponse, status_code=status.HTTP_201_CREATED)
def issue_invoice(
    payload: InvoiceIssueIn,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_member()),
):
    """
    Issue an invoice: Lyxa is the supplier on this one.

    Every refusal is a sentence rather than a default, because the four things
    that go wrong here - an unknown place of supply, an incomplete tax identity,
    a serial that would be too long, a currency that is not rupees - all produce
    a document somebody else has to fix.
    """
    try:
        invoice = invoice_issue.issue(
            db,
            current_user.tenant_id,
            payload.contact_id,
            [
                invoice_issue.IssueLine(
                    description=line.description,
                    quantity=line.quantity,
                    unit_price=line.unit_price,
                    hsn_sac=line.hsn_sac or "",
                    unit=line.unit or "",
                    tax_rate_bp=line.tax_rate_bp,
                    price_book_item_id=line.price_book_item_id,
                )
                for line in _checked_lines(payload.items)
            ],
            actor_id=current_user.id,
            due_date=payload.due_date,
            commit=False,
        )
    except invoice_issue.IssueRefused as exc:
        db.rollback()
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc))
    except price_book.PriceRefused as refused:
        # The same fact and the same status as a quote that disagrees with the
        # book: the caller fixes the number, not the document.
        db.rollback()
        raise HTTPException(status_code=status.HTTP_422_UNPROCESSABLE_ENTITY, detail=str(refused))
    except LookupError as missing:
        db.rollback()
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(missing))

    # The answer is built before anything is committed, so a value the response
    # model refuses cannot leave an issued invoice behind: no row, no serial.
    try:
        answer = InvoiceResponse.model_validate(invoice)
    except Exception:
        db.rollback()
        raise

    db.commit()
    db.refresh(invoice)
    return answer


@router.post("/invoices/{invoice_id}/issue", response_model=InvoiceResponse)
def issue_draft_invoice(
    invoice_id: int,
    payload: InvoiceIssueDraftIn,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_member()),
):
    """
    Issue a draft that is already in the register.

    The other half of the draft route: a draft has no serial and no tax document,
    so it cannot take a payment and nothing can be chased against it. Issuing it
    goes through the same identity guard, the same tax and the same serial
    writer as creating and issuing in one step, applied to the row that exists.

    The body carries only the Rule 46 details the draft form does not ask for -
    an HSN or SAC code, a unit and a tax rate per line. Everything the customer
    agreed to stays the draft's own.
    """
    try:
        invoice = invoice_issue.issue_draft(
            db,
            current_user.tenant_id,
            invoice_id,
            {
                line.item_id: invoice_issue.LineGst(
                    hsn_sac=line.hsn_sac,
                    unit=line.unit,
                    tax_rate_bp=line.tax_rate_bp,
                )
                for line in payload.items
            },
            actor_id=current_user.id,
            due_date=payload.due_date,
            commit=False,
        )
    except invoice_issue.IssueNotFound as exc:
        db.rollback()
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc))
    except invoice_issue.IssueRefused as exc:
        db.rollback()
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc))

    # Same discipline as issuing a new invoice: the answer is built before
    # anything is committed, so a value the response model refuses cannot leave
    # an issued invoice behind - no status change, no serial.
    try:
        answer = InvoiceResponse.model_validate(invoice)
    except Exception:
        db.rollback()
        raise

    db.commit()
    db.refresh(invoice)
    return answer


@router.put("/invoices/{invoice_id}/document", response_model=InvoiceResponse)
def attach_invoice_document(
    invoice_id: int,
    payload: InvoiceDocumentIn,
    service: FinanceService = Depends(get_service),
    current_user: User = Depends(require_member()),
):
    """
    Attach the invoice the workspace's accounting tool issued.

    This product carries the document, it does not issue one: the issuer, the
    number and the date are read off the file the workspace uploaded.
    """
    return service.attach_document(
        current_user.tenant_id,
        invoice_id,
        file_id=payload.file_id,
        issuer=payload.issuer,
        number=payload.number,
        document_date=payload.document_date,
    )


@router.get("/invoices", response_model=List[Union[InvoiceResponse, InvoiceSummaryResponse]])
def list_invoices(
    response: Response,
    skip: int = Query(0, ge=0),
    limit: int = Query(100, ge=1, le=1000),
    service: FinanceService = Depends(get_service),
    current_user: User = Depends(require_viewer())
):
    """
    List all invoices for the authenticated user's tenant.
    """
    set_total(response, service.count_invoices(current_user.tenant_id))
    role = current_user.role.name if current_user.role else None

    # A row that cannot be read is not dropped from this list. It used to be,
    # with a count in a header and a line in the log - and the result was a
    # register that answered 200 with fewer invoices than its own X-Total-Count
    # said, which is a money screen that under-reports. Whoever noticed had to
    # read a header to find out. The honest answer is to fail, naming the row,
    # so the invoice can be found and fixed instead of quietly missing.
    rows = []
    for invoice in service.list_invoices(current_user.tenant_id, skip, limit):
        try:
            rows.append(invoice_view(role, invoice))
        except ValidationError as exc:
            logger.error(
                "invoice %s in workspace %s cannot be serialized: %s",
                invoice.id,
                current_user.tenant_id,
                exc,
            )
            # 409, not 500: a 500 body is scrubbed to one fixed sentence so a
            # provider's text cannot leak through it, and a refusal that cannot
            # name the invoice is the same dead end as a count in a header.
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail=(
                    f"Invoice #{invoice.id} cannot be read: its stored data does not "
                    "match what the invoice register expects. Nothing is missing - the "
                    "register refuses to show the rest without it."
                ),
            ) from exc
    return rows

@router.get(
    "/invoices/{invoice_id}",
    response_model=Union[InvoiceResponse, InvoiceSummaryResponse],
)
def get_invoice(
    invoice_id: int,
    service: FinanceService = Depends(get_service),
    current_user: User = Depends(require_viewer())
):
    """
    Get a specific invoice with its line items and payment history.
    """
    invoice = service.get_invoice(current_user.tenant_id, invoice_id)
    role = current_user.role.name if current_user.role else None
    try:
        return invoice_view(role, invoice)
    except ValidationError as exc:
        # The same refusal the register gives, on the route a person reaches by
        # opening the row the register pointed at. It answered the scrubbed 500
        # until this existed, which is the one answer that cannot say which row
        # or why - the register beside it names the invoice and this did not.
        logger.error(
            "invoice %s in workspace %s cannot be serialized: %s",
            invoice.id,
            current_user.tenant_id,
            exc,
        )
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=(
                f"Invoice #{invoice.id} cannot be read: its stored data does not "
                "match what this screen expects. The invoice still exists and still "
                "counts in the totals."
            ),
        ) from exc

@router.post("/invoices/{invoice_id}/send-email", response_model=InvoiceEmailedOut)
def email_issued_invoice(
    invoice_id: int,
    payload: InvoiceEmailIn,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_member()),
):
    """
    Email an invoice we issued, with the PDF attached.

    The PDF is rendered from the row at send time, so what the customer receives
    is what the record says now rather than what it said when it was issued.
    """
    try:
        recipient = invoice_email.send(
            db,
            current_user.tenant_id,
            invoice_id,
            to_email=str(payload.to_email) if payload.to_email else None,
        )
    except invoice_email.InvoiceNotFound as exc:
        # 404, not 400: another workspace's id and a made-up id must look the same.
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc))
    except invoice_email.InvoiceEmailRefused as exc:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc))
    except EmailSuppressed as exc:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=str(exc))
    return InvoiceEmailedOut(sent_to=recipient)


@router.delete("/invoices/{invoice_id}", status_code=status.HTTP_204_NO_CONTENT)
def discard_draft(
    invoice_id: int,
    confirm_password: Optional[str] = Header(None, alias=CONFIRM_HEADER),
    service: FinanceService = Depends(get_service),
    current_user: User = Depends(require_member()),
):
    """
    Throw away a draft that was never issued.

    An issued invoice is a financial record and is never deleted; voiding is its
    only exit. A draft has no serial, no tax document and cannot take a payment,
    so a draft made by mistake is not a record of anything - and until this route
    existed it could not be removed either, which made it immortal.

    The caller proves it is them first, the same as every other destructive
    action in this product.
    """
    require_password(current_user, confirm_password)
    try:
        service.delete_draft(
            current_user.tenant_id, invoice_id, actor_id=current_user.id
        )
    except ValueError as exc:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=str(exc))


@router.patch("/invoices/{invoice_id}/customer", response_model=InvoiceResponse)
def reassign_invoice(
    invoice_id: int,
    payload: InvoiceCustomerIn,
    service: FinanceService = Depends(get_service),
    current_user: User = Depends(require_member()),
):
    """
    Move an invoice to another customer in the workspace.

    The customer delete says "Void or reassign them before deleting the customer".
    Until this route existed the second half of that sentence pointed at nothing.
    """
    try:
        invoice = service.reassign_invoice(
            current_user.tenant_id, invoice_id, payload.contact_id, actor_id=current_user.id
        )
    except Refusal as refused:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=str(refused))
    if invoice is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Invoice not found")
    return invoice


@router.post("/invoices/{invoice_id}/void", response_model=InvoiceResponse)
def void_invoice(
    invoice_id: int,
    payload: InvoiceVoidIn,
    service: FinanceService = Depends(get_service),
    current_user: User = Depends(require_member()),
):
    """
    Void an invoice we issued. The serial stays; the row says when and why.

    A number that disappears from the register is worse than one marked
    cancelled, which is why this does not delete anything.
    """
    try:
        return service.void_invoice(
            current_user.tenant_id,
            invoice_id,
            reason=payload.reason,
            actor_id=current_user.id,
        )
    except ValueError as exc:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc))


@router.post("/invoices/{invoice_id}/credit-notes", response_model=InvoiceResponse)
def credit_invoice(
    invoice_id: int,
    payload: CreditNoteIn,
    service: FinanceService = Depends(get_service),
    current_user: User = Depends(require_member()),
):
    """
    Take money off an invoice that has already been issued.

    The invoice keeps its total and its number: it is a document the customer
    holds. What this changes is what is still owed, which the response's balance
    answers.
    """
    try:
        return service.credit_invoice(
            current_user.tenant_id,
            invoice_id,
            amount=payload.amount,
            reason=payload.reason,
            actor_id=current_user.id,
        )
    except ValueError as exc:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc))


@router.get("/gst/supplier", response_model=GstSupplierOut)
def gst_supplier(
    db: Session = Depends(get_db),
    # The workspace's own tax identity is billing, so a read-only role does not
    # get it. A member still can: they print invoices.
    current_user: User = Depends(require_member()),
):
    """The workspace's own tax identity, which every issued invoice prints."""
    from app.models.tenant import Tenant

    tenant = db.query(Tenant).filter(Tenant.id == current_user.tenant_id).first()
    if tenant is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="No such workspace.")
    return GstSupplierOut(
        legal_name=tenant.legal_name,
        gstin=tenant.gstin,
        state_code=tenant.state_code,
        address_line1=tenant.address_line1,
        address_line2=tenant.address_line2,
        city=tenant.city,
        postal_code=tenant.postal_code,
    )


@router.get("/gst/summary", response_model=GstSummaryOut)
def gst_output_tax(
    from_date: datetime = Query(..., description="Inclusive start of the period"),
    to_date: datetime = Query(..., description="Exclusive end of the period"),
    db: Session = Depends(get_db),
    current_user: User = Depends(require_member()),
):
    """
    Output tax for a period, by rate and by CGST/SGST against IGST.

    Read from the invoice lines rather than the ledger: the ledger knows the
    total tax, and only the lines know how much of it went out as which.
    """
    summary = gst_summary.summarise(db, current_user.tenant_id, from_date, to_date)
    return GstSummaryOut(
        from_date=summary.from_date,
        to_date=summary.to_date,
        invoice_count=summary.invoice_count,
        taxable_value=summary.taxable_value,
        cgst=summary.cgst,
        sgst=summary.sgst,
        igst=summary.igst,
        tax_total=summary.tax_total,
        by_rate=[
            GstRateRow(
                tax_rate_bp=row.tax_rate_bp,
                taxable_value=row.taxable_value,
                cgst=row.cgst,
                sgst=row.sgst,
                igst=row.igst,
                tax=row.tax,
            )
            for row in summary.rows()
        ],
    )


@router.post("/payments", response_model=InvoiceResponse)
def record_payment(
    payment_in: PaymentCreate,
    service: FinanceService = Depends(get_service),
    current_user: User = Depends(require_member())
):
    """
    Record a Payment against an Invoice.
    
    - Updates Invoice status (Partial/Paid).
    - Creates a Ledger Entry (Credit Cash).
    - Returns the updated Invoice.
    
    Error Handling:
    - 400: Overpayment attempt or business rule violation
    - 404: Invoice not found (or belongs to another tenant)
    - 500: System error (logged with full context)
    """
    try:
        return service.process_payment(
            tenant_id=current_user.tenant_id, 
            schema=payment_in
        )
    except HTTPException as e:
        # CRITICAL: Re-raise HTTPExceptions directly (preserves 400/404 status codes)
        # This prevents overpayment errors from becoming 500 errors
        logger.info(f"Payment endpoint - HTTPException: {e.status_code} - {e.detail}")
        raise
    except Exception as e:
        # Catch unexpected errors to prevent 500 crashes without context.
        # Deliberately does not claim the payment did not happen: the failure
        # can land after the provider accepted it.
        raise internal_error(
            "process payment",
            e,
            message="We could not confirm that payment. Check the invoice before retrying.",
        )

#: The send can fail after Meta already accepted the document, so the only true
#: thing to say is that we could not confirm it.
WHATSAPP_UNCERTAIN = (
    "We could not confirm the invoice document was sent. "
    "Check the conversation before resending."
)


@router.post(
    "/invoices/{invoice_id}/send-document",
    response_model=InvoiceDocumentSent,
    status_code=status.HTTP_200_OK,
)
async def send_invoice_document(
    invoice_id: int,
    payload: InvoiceDocumentSendIn,
    idempotency_key: Optional[str] = Header(None, alias="Idempotency-Key"),
    current_user: User = Depends(require_member()),
    db: Session = Depends(get_db),
):
    """
    Send the invoice the accounting tool issued to the customer over WhatsApp.

    The document is uploaded to the provider and sent by its id, not by a public
    link: the file store serves it to this workspace only, and a link that
    anybody could open would hand the customer's invoice to whoever found it.

    Consent and the 24-hour window are checked here exactly as they are for any
    other free-form message. An invoice is a service message, which is the
    purpose recorded on the send, so a customer who withdrew consent is not
    messaged because the invoice is owed to them.
    """
    from app.integrations.whatsapp_client import WhatsAppAPIError, whatsapp_client
    from app.models.chat import ChatMessage
    from app.models.crm import Contact
    from app.services.chat_service import ChatService

    endpoint = "POST /v1/api/finance/invoices/{invoice_id}/send-document"
    try:
        stored = reserve(
            db,
            current_user.tenant_id,
            idempotency_key,
            endpoint,
            {"invoice_id": invoice_id, **payload.model_dump()},
        )
    except IdempotencyConflict as conflict:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=str(conflict))
    if stored is not None:
        return stored

    try:
        invoice = FinanceService(db).repo.get_invoice(invoice_id, current_user.tenant_id)
        if invoice is None:
            raise HTTPException(status_code=404, detail="Invoice not found")
        if invoice.document_file_id is not None:
            try:
                stored_file, content = file_store.read(
                    db, current_user.tenant_id, invoice.document_file_id
                )
            except file_store.FileRefused as refused:
                raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=str(refused))
            send_filename = stored_file.filename
            send_mime = stored_file.mime_type
            send_file_id = stored_file.id
        else:
            # No uploaded document: this is an invoice we issued ourselves, so
            # the PDF is rendered from the row at send time. A document stored at
            # issue would go stale the moment the row changed, and a stale
            # invoice is worse than a slow send.
            try:
                content, send_filename = invoice_email.render_for_customer(
                    db, current_user.tenant_id, invoice
                )
            except invoice_email.InvoiceEmailRefused as refused:
                raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=str(refused))
            send_mime = "application/pdf"
            send_file_id = None
            # Nothing typed: the customer still needs to know what arrived and
            # when it is due, so the caption is composed from the invoice.
            if not (payload.caption or "").strip():
                payload = payload.model_copy(
                    update={"caption": invoice_email.default_caption(invoice)}
                )

        typed = (payload.to_number or "").strip()
        if not typed:
            contact = (
                db.query(Contact)
                .filter(
                    Contact.id == invoice.contact_id,
                    Contact.tenant_id == current_user.tenant_id,
                )
                .first()
            )
            typed = (contact.phone or "").strip() if contact else ""
        if not typed:
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail=(
                    "This invoice's customer has no phone number, so there is nowhere to send it. "
                    "Add one to the customer, or give a number to send to."
                ),
            )
        # One spelling for the send, the consent check, the open window and the
        # throttle: each of those looks the number up, and a number they spell
        # differently from the conversation is a customer the workspace already
        # messaged and is about to message again.
        try:
            to_number = mobile_phone(typed)
        except PhoneRefused as refused:
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_ENTITY, detail=str(refused)
            )

        try:
            creds = whatsapp_credentials(db, current_user.tenant_id)
        except CredentialsNotConfigured as e:
            raise HTTPException(status_code=400, detail=str(e))

        require_consent(db, current_user.tenant_id, to_number, "service")
        require_open_window(db, current_user.tenant_id, to_number)
        send_throttle.check(current_user.tenant_id, to_number)
        # An invoice sent on WhatsApp spends the workspace's day like any other
        # message; the cap is on the number, not on one screen.
        send_quota.check(current_user.tenant_id, 1)

        media_id = await whatsapp_client.upload_media(
            phone_number_id=creds.phone_number_id,
            access_token=creds.access_token,
            filename=send_filename,
            mime_type=send_mime,
            content=content,
        )
        response = await whatsapp_client.send_document_message(
            phone_number_id=creds.phone_number_id,
            access_token=creds.access_token,
            to_phone=to_number,
            media_id=media_id,
            filename=send_filename,
            caption=payload.caption,
        )

        send_quota.record(current_user.tenant_id)

        chat_svc = ChatService(db)
        convo = chat_svc.upsert_conversation(current_user.tenant_id, to_number)
        provider_message_id = None
        if isinstance(response, dict) and response.get("messages"):
            provider_message_id = response["messages"][0].get("id")

        msg = ChatMessage(
            tenant_id=current_user.tenant_id,
            conversation_id=convo.id,
            from_number="system",  # outgoing
            text=payload.caption or send_filename,
            message_id=provider_message_id,
            message_type="outgoing_document",
            created_at=datetime.now(timezone.utc),
        )
        db.add(msg)
        convo.last_message_at = datetime.now(timezone.utc)
        db.commit()
        db.refresh(msg)

        # The document was accepted, so the number is on WhatsApp. Recorded here
        # for the same reason the inbox records an inbound message: it is what
        # turns the warning off once the number is fixed.
        note_the_number_on(db, current_user.tenant_id, to_number)

        answer = InvoiceDocumentSent(
            status="sent",
            message_id=msg.id,
            provider_message_id=provider_message_id,
            to_number=to_number,
            file_id=send_file_id,
            filename=send_filename,
            caption=payload.caption,
        ).model_dump()
        complete(db, current_user.tenant_id, idempotency_key, 200, answer)
        return answer
    except HTTPException:
        release(db, current_user.tenant_id, idempotency_key)
        raise
    except WhatsAppAPIError as e:
        logger.warning("WhatsApp refused the invoice document: %s (code %s)", e.message, e.code)
        # The refusal is also a fact about the number when it is 131026, and this
        # dialog is the surface that just learned it: record it so the next send
        # warns before it tries rather than failing the same way again.
        note_the_number(db, current_user.tenant_id, to_number, e)
        release(db, current_user.tenant_id, idempotency_key)
        if e.status_code is not None and 400 <= e.status_code < 500:
            # Meta's own text ("(#131026) Message undeliverable") names neither
            # the number nor what to do, so the dialog shows the product's
            # sentence instead. The provider's words stay in the log above.
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail=send_refusal(to_number, e),
            )
        raise internal_error("send invoice document", e, message=WHATSAPP_UNCERTAIN)
    except Exception as e:
        logger.error("WhatsApp invoice document error: %s", str(e))
        release(db, current_user.tenant_id, idempotency_key)
        raise internal_error("send invoice document", e, message=WHATSAPP_UNCERTAIN)

class InvoiceHistoryRow(BaseModel):
    """One money change on an invoice, oldest last."""

    id: int
    entity: str
    entity_id: Optional[int] = None
    action: str
    changed_by: Optional[int] = None
    changed_by_name: Optional[str] = None
    changed_at: datetime
    before: Optional[dict] = None
    after: Optional[dict] = None


@router.get("/invoices/{invoice_id}/history", response_model=List[InvoiceHistoryRow])
def invoice_history(
    invoice_id: int,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_viewer()),
):
    """
    What changed on this invoice, in the order it happened.

    Read where a person looks for it, which is the invoice itself. The rows are
    written by the database, so this is the whole story rather than the part
    somebody remembered to log: every amount, line item and payment, with the
    old value next to the new one and who made the change.
    """
    invoice = (
        db.query(Invoice)
        .filter(Invoice.id == invoice_id, Invoice.tenant_id == current_user.tenant_id)
        .first()
    )
    if invoice is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Invoice not found")

    rows = (
        db.query(InvoiceHistory)
        .filter(
            InvoiceHistory.tenant_id == current_user.tenant_id,
            InvoiceHistory.invoice_id == invoice_id,
        )
        .order_by(InvoiceHistory.id.desc())
        .limit(200)
        .all()
    )
    names = dict(
        db.query(User.id, User.name)
        .filter(User.tenant_id == current_user.tenant_id, User.id.in_([r.changed_by for r in rows if r.changed_by]))
        .all()
    ) if any(r.changed_by for r in rows) else {}

    return [
        InvoiceHistoryRow(
            id=row.id,
            entity=row.entity,
            entity_id=row.entity_id,
            action=row.action,
            changed_by=row.changed_by,
            changed_by_name=names.get(row.changed_by),
            changed_at=row.changed_at,
            before=row.before,
            after=row.after,
        )
        for row in rows
    ]
