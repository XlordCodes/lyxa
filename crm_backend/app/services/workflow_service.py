# app/services/workflow_service.py
"""
Module: Workflow Service
Context: Pod B - Module 5 (Automation)

Orchestrates cross-domain logic: Finance -> Inventory -> Audit.
"""

from sqlalchemy.orm import Session
from fastapi import HTTPException

from app.models.finance import Invoice
from app.services.audit_service import AuditService
from app.repos.inventory_repo import InventoryRepo

class WorkflowService:
    """
    Invoice-paid side effects.

    NOT WIRED. ``process_invoice_payment`` deducts stock when an invoice is paid,
    and nothing calls it: the live payment path is FinanceService.process_payment,
    which records the payment, updates the invoice and writes the ledger, and does
    not touch inventory.

    It is kept rather than deleted because it encodes a business rule that is a
    decision, not a bug: whether stock moves when an invoice is issued or when it
    is paid differs by business. The choice belongs to whoever runs the workspace.
    """
    def __init__(self, db: Session):
        self.db = db
        self.audit = AuditService(db)
        self.inventory_repo = InventoryRepo(db)

    def process_invoice_payment(self, tenant_id: int, user_id: int, invoice_id: int):
        """
        Triggered when an Invoice is PAID.
        1. Deducts Stock.
        2. Logs Audit.
        """
        # 1. Fetch Invoice
        # Note: We rely on the relationship 'items' being loaded or available
        invoice = self.db.query(Invoice).filter(
            Invoice.id == invoice_id, 
            Invoice.tenant_id == tenant_id
        ).first()

        if not invoice:
            raise HTTPException(status_code=404, detail="Invoice not found")

        # 2. Idempotency Check (Optional but good)
        # In a real app, we check if we already deducted stock for this invoice.
        # For this MVP, we rely on the caller ensuring strict state transitions.

        # 3. Process Inventory
        results = []
        if invoice.items:
            for item in invoice.items:
                # We assume InvoiceItem has a product_id. 
                # If your Finance module stores product_id, use it.
                if hasattr(item, 'product_id') and item.product_id:
                    try:
                        # Fetch the Product object for the repo method
                        product = self.inventory_repo.get_product(
                            tenant_id=tenant_id,
                            product_id=item.product_id
                        )
                        if not product:
                            raise HTTPException(
                                status_code=404, 
                                detail=f"Product {item.product_id} not found in tenant"
                            )
                        # Deduct stock
                        self.inventory_repo.create_transaction(
                            product=product,
                            change=-(item.quantity), 
                            reason="sale",
                            ref_id=f"INV-{invoice.id}"
                        )
                        results.append(f"Deducted {item.quantity} for Product {item.product_id}")
                    except Exception as e:
                        # Log but continue? Or Fail?
                        # Workflow: fail hard to ensure consistency
                        raise HTTPException(status_code=500, detail=f"Stock error: {str(e)}")

        # 4. Audit Log (Auto-captures Trace ID now)
        self.audit.log_event(
            actor_id=user_id,
            entity="Invoice",
            entity_id=invoice.id,
            action="workflow_payment_processed",
            changes={
                "status": "PAID",
                "workflow": "stock_deduction", 
                "details": results
            },
            tenant_id=tenant_id
        )
        
        return {"status": "success", "operations": results}