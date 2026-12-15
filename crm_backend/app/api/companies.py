# app/api/companies.py
"""
Companies: the firm, the people at it, and who may see them.

Reads are a viewer's, like every other record in the workspace - somebody who
cannot see which firm a customer belongs to cannot answer the customer. Writes
are a member's, and every one of them writes an audit row, because "who moved
this contact to another company" is a question that gets asked.
"""

from typing import List, Optional

from fastapi import APIRouter, Depends, HTTPException, Query, status
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from app.core.permissions import require_member, require_viewer
from app.database import get_db
from app.models.auth import User
from app.services.company_service import CompanyService

router = APIRouter()


def get_service(db: Session = Depends(get_db)) -> CompanyService:
    return CompanyService(db)


class CompanyOut(BaseModel):
    id: int
    name: str
    domain: Optional[str] = None
    website: Optional[str] = None
    notes: Optional[str] = None
    contact_count: int = 0


class CompanyContactOut(BaseModel):
    contact_id: int
    name: str
    email: Optional[str] = None
    phone: Optional[str] = None
    title: Optional[str] = None
    is_primary: bool = False


class CompanyDetailOut(CompanyOut):
    contacts: List[CompanyContactOut] = Field(default_factory=list)


class CompanyIn(BaseModel):
    name: str = Field(..., min_length=1, max_length=200)
    domain: Optional[str] = Field(None, max_length=200)
    website: Optional[str] = Field(None, max_length=300)
    notes: Optional[str] = None


class CompanyUpdateIn(BaseModel):
    name: Optional[str] = Field(None, min_length=1, max_length=200)
    domain: Optional[str] = Field(None, max_length=200)
    website: Optional[str] = Field(None, max_length=300)
    notes: Optional[str] = None


class LinkIn(BaseModel):
    contact_id: int
    title: Optional[str] = Field(None, max_length=120)
    is_primary: bool = False


def _out(service: CompanyService, tenant_id: int, company) -> CompanyOut:
    return CompanyOut(
        id=company.id,
        name=company.name,
        domain=company.domain,
        website=company.website,
        notes=company.notes,
        contact_count=service.contact_count(tenant_id, company.id),
    )


@router.get("/contacts/{contact_id}/companies", response_model=List[CompanyOut])
def companies_for_contact(
    contact_id: int,
    service: CompanyService = Depends(get_service),
    current_user: User = Depends(require_viewer()),
):
    """
    The firms this person is at, the first one first.

    On the contact rather than on the company because this is the question the
    drawer asks: opening a customer should say who they work for without a search
    on another page.
    """
    from app.models.crm import Contact

    contact = (
        service.db.query(Contact)
        .filter(Contact.id == contact_id, Contact.tenant_id == current_user.tenant_id)
        .first()
    )
    if contact is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Contact not found")
    return [
        _out(service, current_user.tenant_id, company)
        for company in service.for_contact(current_user.tenant_id, contact.id)
    ]


@router.get("/companies", response_model=List[CompanyOut])
def list_companies(
    query: Optional[str] = Query(None, description="Name or domain"),
    service: CompanyService = Depends(get_service),
    current_user: User = Depends(require_viewer()),
):
    return [_out(service, current_user.tenant_id, c) for c in service.list(current_user.tenant_id, query)]


@router.post("/companies", response_model=CompanyOut, status_code=status.HTTP_201_CREATED)
def create_company(
    payload: CompanyIn,
    service: CompanyService = Depends(get_service),
    current_user: User = Depends(require_member()),
):
    company = service.create(current_user.tenant_id, current_user, payload)
    return _out(service, current_user.tenant_id, company)


@router.get("/companies/{company_id}", response_model=CompanyDetailOut)
def read_company(
    company_id: int,
    service: CompanyService = Depends(get_service),
    current_user: User = Depends(require_viewer()),
):
    company = service.get(current_user.tenant_id, company_id)
    base = _out(service, current_user.tenant_id, company)
    return CompanyDetailOut(
        **base.model_dump(),
        contacts=service.contacts(current_user.tenant_id, company.id),
    )


@router.patch("/companies/{company_id}", response_model=CompanyOut)
def update_company(
    company_id: int,
    payload: CompanyUpdateIn,
    service: CompanyService = Depends(get_service),
    current_user: User = Depends(require_member()),
):
    company = service.update(current_user.tenant_id, current_user, company_id, payload)
    return _out(service, current_user.tenant_id, company)


@router.post("/companies/{company_id}/contacts", response_model=CompanyDetailOut, status_code=201)
def link_contact(
    company_id: int,
    payload: LinkIn,
    service: CompanyService = Depends(get_service),
    current_user: User = Depends(require_member()),
):
    service.link(
        current_user.tenant_id,
        current_user,
        company_id,
        payload.contact_id,
        title=payload.title,
        is_primary=payload.is_primary,
    )
    return read_company(company_id, service=service, current_user=current_user)


@router.delete("/companies/{company_id}/contacts/{contact_id}", response_model=CompanyDetailOut)
def unlink_contact(
    company_id: int,
    contact_id: int,
    service: CompanyService = Depends(get_service),
    current_user: User = Depends(require_member()),
):
    service.unlink(current_user.tenant_id, current_user, company_id, contact_id)
    return read_company(company_id, service=service, current_user=current_user)
