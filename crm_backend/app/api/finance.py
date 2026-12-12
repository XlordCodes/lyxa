# app/api/finance.py
"""
Module: Finance API Router
Context: Pod B - Business Logic.

Exposes REST endpoints for Invoicing and Payments.
Delegates logic to FinanceService (Double-Entry Bookkeeping).
"""

import logging
from typing import List
from fastapi import APIRouter, Depends, HTTPException, Query, Response, status
from sqlalchemy.orm import Session

# --- Core Imports ---
from app.database import get_db
from app.core.errors import internal_error
from app.models.auth import User
from app.core.permissions import require_member, require_viewer

# --- Domain Imports ---
# FIX: Use InvoiceResponse to match your actual schema file
from app.schemas.finance import InvoiceCreate, InvoiceDocumentIn, InvoiceResponse, PaymentCreate
from app.api.pagination import set_total
from app.services.finance_service import FinanceService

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
            schema=invoice_in
        )
    except ValueError as e:
        # A contact id that is not ours is a request to fix, not a failure to
        # report as ours.
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(e))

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


@router.get("/invoices", response_model=List[InvoiceResponse])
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
    return service.list_invoices(current_user.tenant_id, skip, limit)

@router.get("/invoices/{invoice_id}", response_model=InvoiceResponse)
def get_invoice(
    invoice_id: int,
    service: FinanceService = Depends(get_service),
    current_user: User = Depends(require_viewer())
):
    """
    Get a specific invoice with its line items and payment history.
    """
    return service.get_invoice(current_user.tenant_id, invoice_id)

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