# app/api/contacts.py
"""
Module: Contacts API Router
Context: Pod A - Interface Layer.

Exposes REST endpoints for managing Contacts.
Delegates all business logic, validation, and caching to ContactService.
"""

from typing import List
from fastapi import APIRouter, HTTPException, Depends, Query, Response, status
from sqlalchemy.orm import Session

from app.database import get_db
from app.models.auth import User
from app.core.permissions import require_member, require_viewer 
from app.api.pagination import set_total
from app.services.contact_service import ContactService
from app.schemas.crm import ContactCreate, ContactUpdate, ContactOut

router = APIRouter()

# --- Dependency Injection ---

def get_service(db: Session = Depends(get_db)) -> ContactService:
    """
    Factory to create the ContactService with the current DB session.
    """
    return ContactService(db)

# --- Endpoints ---

@router.post("/contacts", response_model=ContactOut, status_code=status.HTTP_201_CREATED)
async def create_contact(
    contact: ContactCreate, 
    current_user: User = Depends(require_member()),
    service: ContactService = Depends(get_service)
):
    """
    Create a new contact in the caller's workspace.

    The caller becomes the contact's owner (an assignment, not a permission),
    and the workspace's cached contact list is invalidated.
    """
    if not current_user.tenant_id:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST, 
            detail="User must belong to a tenant to create contacts."
        )

    try:
        return await service.create_contact(
            tenant_id=current_user.tenant_id,
            owner_id=current_user.id,
            data=contact
        )
    except ValueError as e:
        # Catch duplicate email/phone errors from service
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(e))
    except Exception as e:
        raise HTTPException(status_code=status.HTTP_500_INTERNAL_SERVER_ERROR, detail="Internal Server Error")

@router.get("/contacts", response_model=List[ContactOut])
async def get_contacts(
    response: Response,
    skip: int = Query(0, ge=0),
    limit: int = Query(100, ge=1, le=1000),
    q: str | None = Query(None, description="Search name, email, phone or company"),
    sort: str = Query("created_at", description="name, email, phone or created_at"),
    order: str = Query("desc", description="asc or desc"),
    current_user: User = Depends(require_viewer()),
    service: ContactService = Depends(get_service)
):
    """
    Get the workspace's contacts.

    Workspace-wide: every role reads every contact in the workspace. The
    contact's owner_id records who it is assigned to, not who may see it.
    Uses Read-Through Caching (Redis), keyed per workspace.
    """
    # The sort is a workspace question, not a page question. Sorting the rows
    # already loaded answers "the first 25 names, in order", which reads as
    # "the first 25 contacts by name" and is a different list.
    set_total(response, await service.count_contacts(tenant_id=current_user.tenant_id, q=q))
    return await service.list_contacts(
        tenant_id=current_user.tenant_id,
        skip=skip,
        limit=limit,
        q=q,
        sort=sort,
        order=order,
    )

@router.get("/contacts/{contact_id}", response_model=ContactOut)
async def get_contact(
    contact_id: int, 
    current_user: User = Depends(require_viewer()),
    service: ContactService = Depends(get_service)
):
    """
    Get a specific contact by ID.
    """
    try:
        return await service.get_contact(contact_id, current_user.tenant_id)
    except ValueError:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Contact not found")

@router.put("/contacts/{contact_id}", response_model=ContactOut)
async def update_contact(
    contact_id: int,
    contact_update: ContactUpdate,
    current_user: User = Depends(require_member()),
    service: ContactService = Depends(get_service)
):
    """
    Update a contact in the caller's workspace.

    Any member may update any contact in the workspace; the cached list is
    cleared for the whole workspace.
    """
    try:
        return await service.update_contact(contact_id, current_user.tenant_id, contact_update)
    except ValueError as e:
        # Check if error message implies 'Not Found' or 'Conflict'
        if "not found" in str(e).lower():
             raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Contact not found")
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(e))

@router.delete("/contacts/{contact_id}")
async def delete_contact(
    contact_id: int, 
    current_user: User = Depends(require_member()),
    service: ContactService = Depends(get_service)
):
    """
    Delete a contact.
    """
    try:
        await service.delete_contact(contact_id, current_user.tenant_id)
        return {"status": "deleted"}
    except ValueError:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Contact not found")