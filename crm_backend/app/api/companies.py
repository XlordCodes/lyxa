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
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy.orm import Session

from app.core.permissions import require_member, require_viewer
from app.database import get_db
from app.models.auth import User
from app.core.errors import Refusal
from app.services import record_merge
from app.services.company_service import CompanyService

router = APIRouter()


def get_service(db: Session = Depends(get_db)) -> CompanyService:
    """The service for this request, built on the request's session."""
    return CompanyService(db)


class CompanyOut(BaseModel):
    """A company as a list row: the firm and how many people are at it."""

    id: int
    name: str
    domain: Optional[str] = None
    website: Optional[str] = None
    notes: Optional[str] = None
    contact_count: int = 0


class CompanyContactOut(BaseModel):
    """One person at a company, with the title they hold there."""

    contact_id: int
    name: str
    email: Optional[str] = None
    phone: Optional[str] = None
    title: Optional[str] = None
    is_primary: bool = False


class CompanyDetailOut(CompanyOut):
    """A company with the people linked to it."""

    contacts: List[CompanyContactOut] = Field(default_factory=list)


class CompanyIn(BaseModel):
    """A new company. The domain is what keeps one firm to one record."""

    name: str = Field(..., min_length=1, max_length=200)
    domain: Optional[str] = Field(None, max_length=200)
    website: Optional[str] = Field(None, max_length=300)
    notes: Optional[str] = None


class CompanyUpdateIn(BaseModel):
    """A partial change: only the fields that are present are applied."""

    name: Optional[str] = Field(None, min_length=1, max_length=200)
    domain: Optional[str] = Field(None, max_length=200)
    website: Optional[str] = Field(None, max_length=300)
    notes: Optional[str] = None


class LinkIn(BaseModel):
    """A contact to attach to the company, and what they do there."""

    contact_id: int
    title: Optional[str] = Field(None, max_length=120)
    is_primary: bool = False


def _out(service: CompanyService, tenant_id: int, company) -> CompanyOut:
    """One company in the list shape, with its contact count read per row."""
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
    """Every company in the workspace, narrowed by a name-or-domain term."""
    return [_out(service, current_user.tenant_id, c) for c in service.list(current_user.tenant_id, query)]


@router.post("/companies", response_model=CompanyOut, status_code=status.HTTP_201_CREATED)
def create_company(
    payload: CompanyIn,
    service: CompanyService = Depends(get_service),
    current_user: User = Depends(require_member()),
):
    """Create a company. A domain another company holds is refused, not merged."""
    company = service.create(current_user.tenant_id, current_user, payload)
    return _out(service, current_user.tenant_id, company)


class DuplicateSideOut(BaseModel):
    """One side of a pair: enough to recognise the firm without opening it."""

    id: int
    name: str
    phone: Optional[str] = None
    email: Optional[str] = None
    domain: Optional[str] = None


class DuplicatePairOut(BaseModel):
    """Two firms that may be one, and why."""

    keep: DuplicateSideOut
    other: DuplicateSideOut
    reasons: List[str]


class MergeOut(BaseModel):
    """What a merge did: which record survived, and what moved onto it."""

    kept: int
    merged: int
    moved: dict


@router.get("/companies/duplicates", response_model=List[DuplicatePairOut])
def list_duplicate_companies(
    limit: int = Query(50, ge=1, le=200),
    db: Session = Depends(get_db),
    current_user: User = Depends(require_viewer()),
):
    """Pairs of companies in this workspace that may be one firm, and why."""
    return record_merge.company_candidates(db, current_user.tenant_id, limit=limit)


class CompanyMergeIn(BaseModel):
    """Which firm survives, and which is folded into it."""

    model_config = ConfigDict(extra="forbid")

    keep_id: int = Field(..., ge=1)
    merge_id: int = Field(..., ge=1)


@router.post("/companies/merge", response_model=MergeOut)
async def merge_two_companies(
    payload: CompanyMergeIn,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_member()),
):
    """
    Fold one company into another, moving its quotes and its people.

    A person who was at both firms is at the winner once afterwards: the pair is
    unique on (contact, company), so the loser's duplicate link is what goes.
    """
    try:
        result = record_merge.merge_companies(
            db,
            current_user.tenant_id,
            winner_id=payload.keep_id,
            loser_id=payload.merge_id,
            actor_id=current_user.id,
        )
    except Refusal as refused:
        db.rollback()
        raise HTTPException(status_code=refused.status_code, detail=str(refused))
    return result


@router.get("/companies/{company_id}", response_model=CompanyDetailOut)
def read_company(
    company_id: int,
    service: CompanyService = Depends(get_service),
    current_user: User = Depends(require_viewer()),
):
    """One company with the people linked to it."""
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
    """Change the fields that are present, and audit only what actually changed."""
    company = service.update(current_user.tenant_id, current_user, company_id, payload)
    return _out(service, current_user.tenant_id, company)


@router.post("/companies/{company_id}/contacts", response_model=CompanyDetailOut, status_code=201)
def link_contact(
    company_id: int,
    payload: LinkIn,
    service: CompanyService = Depends(get_service),
    current_user: User = Depends(require_member()),
):
    """Attach a contact to the company and answer with the company as it now is."""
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
    """Remove a contact from the company and answer with the company as it now is."""
    service.unlink(current_user.tenant_id, current_user, company_id, contact_id)
    return read_company(company_id, service=service, current_user=current_user)
