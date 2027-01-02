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
from app.core.errors import Refusal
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

    # A time zone is a name this build knows how to read, or it is a refusal that
    # says so: a typo would otherwise be stored and quietly group every report by
    # the default zone while the settings screen showed what somebody typed.
    if "timezone" in update_data:
        from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

        wanted = (update_data.get("timezone") or "").strip()
        try:
            ZoneInfo(wanted)
        except (ZoneInfoNotFoundError, ValueError):
            raise Refusal(
                f"'{wanted}' is not a time zone this build knows. Use an IANA name "
                "such as Asia/Kolkata or Europe/London."
            )
        update_data["timezone"] = wanted

    # The fallback owner is a person in THIS workspace, and somebody who can act
    # on a lead: naming a viewer, or an id from another workspace, would leave a
    # lead parked with nobody able to pick it up.
    fallback_id = update_data.get("lead_assignment_fallback_user_id")
    if fallback_id is not None:
        person = (
            db.query(User)
            .filter(User.id == fallback_id, User.tenant_id == tenant_id)
            .first()
        )
        if person is None:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail="That person is not in this workspace.",
            )
        if person.role is not None and person.role.name.lower() == "viewer":
            raise Refusal("A viewer cannot be the fallback owner. Change their role first.")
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

    # A time zone is a name this build knows how to read, or it is a refusal that
    # says so: a typo would otherwise be stored and quietly group every report by
    # the default zone while the settings screen showed what somebody typed.
    if "timezone" in update_data:
        from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

        wanted = (update_data.get("timezone") or "").strip()
        try:
            ZoneInfo(wanted)
        except (ZoneInfoNotFoundError, ValueError):
            raise Refusal(
                f"'{wanted}' is not a time zone this build knows. Use an IANA name "
                "such as Asia/Kolkata or Europe/London."
            )
        update_data["timezone"] = wanted

    # The fallback owner is a person in THIS workspace, and somebody who can act
    # on a lead: naming a viewer, or an id from another workspace, would leave a
    # lead parked with nobody able to pick it up.
    fallback_id = update_data.get("lead_assignment_fallback_user_id")
    if fallback_id is not None:
        person = (
            db.query(User)
            .filter(User.id == fallback_id, User.tenant_id == tenant_id)
            .first()
        )
        if person is None:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail="That person is not in this workspace.",
            )
        if person.role is not None and person.role.name.lower() == "viewer":
            raise Refusal("A viewer cannot be the fallback owner. Change their role first.")

    # The identity is validated as a whole, after the patch is applied to a
    # copy of the row: a partial update that leaves half an address, or a GSTIN
    # whose check digit does not match, prints a document that looks complete and
    # is not. Only the fields this request touches are checked, so an unrelated
    # patch does not fail on an identity the workspace has not filled in yet.
    identity_fields = {
        "legal_name",
        "gstin",
        "state_code",
        "address_line1",
        "address_line2",
        "city",
        "postal_code",
    }
    if identity_fields & set(update_data):
        from app.services import gst_identity

        merged = {name: getattr(tenant, name) for name in identity_fields}
        merged.update({k: v for k, v in update_data.items() if k in identity_fields})
        problems = [
            gst_identity.gstin_problem(merged["gstin"]),
            gst_identity.state_code_problem(merged["state_code"]),
            gst_identity.postal_address_problem(
                merged["address_line1"], merged["city"], merged["postal_code"]
            ),
        ]
        if not (merged["legal_name"] or "").strip():
            problems.append("A legal name is required before this workspace can issue an invoice.")
        problems = [problem for problem in problems if problem]
        if problems:
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_ENTITY, detail=" ".join(problems)
            )
        if "gstin" in update_data:
            update_data["gstin"] = gst_identity.normalise_gstin(update_data["gstin"])

    changed = {
        name: {"old": getattr(tenant, name), "new": value}
        for name, value in update_data.items()
        if getattr(tenant, name) != value
    }
    for key, value in update_data.items():
        setattr(tenant, key, value)

    if identity_fields & set(changed):
        # An identity change is audited like any other workspace change: it is
        # the one that moves what future documents print.
        from app.services.audit_service import AuditService

        AuditService(db).log_event(
            actor_id=current_user.id,
            entity="Tenant",
            entity_id=tenant.id,
            action="identity_updated",
            changes={k: v for k, v in changed.items() if k in identity_fields},
            tenant_id=tenant.id,
        )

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
