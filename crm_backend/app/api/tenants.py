# app/api/tenants.py
"""
Module: Tenants API Router
Context: Pod A - Identity & Multi-Tenancy

Exposes endpoints for Tenant Management, specifically tailored
for configuring BYON third-party integrations (Resend, WhatsApp).
"""

from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy.orm import Session

from app.database import get_db
from app.models.auth import User
from app.models.tenant import Tenant
from app.services.sender_identity import sending_mode
from app.core.permissions import require_admin
from app.schemas.tenant import TenantCredentialsUpdate, TenantOut, TenantUpdate

router = APIRouter(prefix="/tenants", tags=["Tenants"])


@router.patch("/{tenant_id}/credentials", response_model=TenantOut)
def update_tenant_credentials(
    tenant_id: int,
    payload: TenantCredentialsUpdate,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_admin())
):
    """
    Updates the third-party integrations credentials for a tenant workspace.
    Restricted to Admins, and only for their own workspace.
    """
    if current_user.tenant_id != tenant_id:
        # Another workspace's tenant answers 404, not 403: a 403 would confirm
        # that this id belongs to somebody, which is exactly what someone
        # walking the id space is looking for.
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Tenant not found",
        )

    tenant = db.query(Tenant).filter(Tenant.id == tenant_id).first()
    if not tenant:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND, 
            detail="Tenant not found"
        )

    # Update only the provided fields
    update_data = payload.model_dump(exclude_unset=True)
    for key, value in update_data.items():
        setattr(tenant, key, value)
    
    db.commit()
    db.refresh(tenant)

    # Construct the safe response object
    # Calculate presence indicators based on the actual DB state
    response = TenantOut.model_validate(tenant)
    response.has_resend_key = bool(tenant.resend_api_key)
    response.has_wa_credentials = bool(tenant.wa_access_token and tenant.wa_phone_number_id)
    response.sending_mode = sending_mode(db, tenant.id).value
    
    return response


@router.patch("/{tenant_id}", response_model=TenantOut)
def update_tenant(
    tenant_id: int,
    payload: TenantUpdate,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_admin())
):
    """
    Updates general workspace settings: its name and its currency.

    The currency is what every amount without a code of its own is shown in,
    so it is a workspace-level decision and only an admin can make it.
    """
    if current_user.tenant_id != tenant_id:
        # 404, not 403: see the note on the credentials route above.
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Tenant not found",
        )

    tenant = db.query(Tenant).filter(Tenant.id == tenant_id).first()
    if not tenant:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Tenant not found"
        )

    update_data = payload.model_dump(exclude_unset=True)
    for key, value in update_data.items():
        setattr(tenant, key, value)

    db.commit()
    db.refresh(tenant)

    response = TenantOut.model_validate(tenant)
    response.has_resend_key = bool(tenant.resend_api_key)
    response.has_wa_credentials = bool(tenant.wa_access_token and tenant.wa_phone_number_id)
    response.sending_mode = sending_mode(db, tenant.id).value

    return response


@router.get("/{tenant_id}", response_model=TenantOut)
def get_tenant(
    tenant_id: int,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_admin())
):
    """
    Retrieve tenant details including configuration presence flags.
    Restricted to Admins, and only for their own workspace.
    """
    if current_user.tenant_id != tenant_id:
        # 404, not 403: see the note on the credentials route above.
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Tenant not found",
        )

    tenant = db.query(Tenant).filter(Tenant.id == tenant_id).first()
    if not tenant:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND, 
            detail="Tenant not found"
        )
        
    response = TenantOut.model_validate(tenant)
    response.has_resend_key = bool(tenant.resend_api_key)
    response.has_wa_credentials = bool(tenant.wa_access_token and tenant.wa_phone_number_id)
    response.sending_mode = sending_mode(db, tenant.id).value
    
    return response
