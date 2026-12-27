# app/services/company_service.py
"""
Companies, and the two rules that keep them usable.

Rule one: a company is found by its domain before its name. Names are typed and
typos are typed more often than domains are; two records for one firm is the
failure mode that makes the whole object pointless.

Rule two: a personal address never creates or joins a company. gmail.com is not a
customer, and an import of personal addresses must not invent one.

The service does the linking in one place, because three paths reach it - a
contact typed in, a contact imported, and an inbound message from an unknown
number - and a rule that lives in one of them is a rule the others do not have.
"""

import logging
from typing import Iterable, List, Optional

from fastapi import HTTPException, status
from sqlalchemy import func
from sqlalchemy.orm import Session

from app.core.domains import company_domain_for
from app.models.company import Company, ContactCompany
from app.models.crm import Contact
from app.services.audit_service import AuditService

logger = logging.getLogger(__name__)


class CompanyService:
    def __init__(self, db: Session):
        """One service per request: every method writes through this session."""
        self.db = db

    # --- reads ---------------------------------------------------------

    def get(self, tenant_id: int, company_id: int) -> Company:
        """The company, or a 404. Another workspace's id answers the same way."""
        company = (
            self.db.query(Company)
            .filter(Company.id == company_id, Company.tenant_id == tenant_id)
            .first()
        )
        if company is None:
            # Another workspace's id and a made-up id answer the same way.
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Company not found")
        return company

    def list(self, tenant_id: int, query: Optional[str] = None) -> List[Company]:
        """The workspace's companies by name, narrowed by a term that matches name or domain."""
        # Live firms only: one merged into another is not a firm a person can act
        # on, and a list that still offered it would send them to the record the
        # merge folded away.
        q = self.db.query(Company).filter(
            Company.tenant_id == tenant_id, Company.deleted_at.is_(None)
        )
        if query:
            like = f"%{query.strip()}%"
            q = q.filter(Company.name.ilike(like) | Company.domain.ilike(like))
        return q.order_by(func.lower(Company.name)).all()

    def contacts(self, tenant_id: int, company_id: int) -> List[dict]:
        """Everyone at this firm, the primary contact first."""
        rows = (
            self.db.query(ContactCompany, Contact)
            .join(Contact, Contact.id == ContactCompany.contact_id)
            .filter(
                ContactCompany.tenant_id == tenant_id,
                ContactCompany.company_id == company_id,
                Contact.tenant_id == tenant_id,
            )
            .order_by(ContactCompany.is_primary.desc(), func.lower(Contact.name))
            .all()
        )
        return [
            {
                "contact_id": contact.id,
                "name": contact.name,
                "email": contact.email,
                "phone": contact.phone,
                "title": link.title,
                "is_primary": link.is_primary,
            }
            for link, contact in rows
        ]

    def for_contact(self, tenant_id: int, contact_id: int) -> List[Company]:
        """The firms this person is at, the first one first."""
        return (
            self.db.query(Company)
            .join(ContactCompany, ContactCompany.company_id == Company.id)
            .filter(
                ContactCompany.tenant_id == tenant_id,
                ContactCompany.contact_id == contact_id,
                Company.tenant_id == tenant_id,
            )
            .order_by(ContactCompany.is_primary.desc(), func.lower(Company.name))
            .all()
        )

    def contact_count(self, tenant_id: int, company_id: int) -> int:
        """How many contacts are linked to this company."""
        return (
            self.db.query(func.count(ContactCompany.id))
            .filter(
                ContactCompany.tenant_id == tenant_id,
                ContactCompany.company_id == company_id,
            )
            .scalar()
            or 0
        )

    # --- writes --------------------------------------------------------

    def create(self, tenant_id: int, actor, payload) -> Company:
        """
        Create a company, refusing a domain another one already has.

        The domain is the field that keeps one firm to one record, so the clash
        is checked before the row exists rather than after.
        """
        domain = (payload.domain or "").strip().lower() or None
        if domain:
            existing = (
                self.db.query(Company)
                .filter(Company.tenant_id == tenant_id, Company.domain == domain)
                .first()
            )
            if existing is not None:
                raise HTTPException(
                    status_code=status.HTTP_409_CONFLICT,
                    detail=f"{existing.name} already has that domain. Two records for one firm is "
                    "what this field exists to prevent.",
                )
        company = Company(
            tenant_id=tenant_id,
            name=payload.name.strip(),
            domain=domain,
            website=(payload.website or "").strip() or None,
            notes=payload.notes,
        )
        self.db.add(company)
        # Flush for the id, write the row, then commit: the row has to be inside
        # the transaction that creates the company, not after it.
        self.db.flush()
        AuditService(self.db).log_event(
            actor_id=actor.id,
            entity="Company",
            entity_id=company.id,
            action="create",
            changes={"name": {"old": None, "new": company.name}},
            tenant_id=tenant_id,
        )
        self.db.commit()
        self.db.refresh(company)
        return company

    def update(self, tenant_id: int, actor, company_id: int, payload) -> Company:
        """
        Apply the fields that are present, and audit only the ones that changed.

        A field set to the value it already has is not written and not audited,
        so the history of a company is a list of changes rather than a list of
        saves.
        """
        company = self.get(tenant_id, company_id)
        changes = {}
        for field in ("name", "website", "notes", "domain"):
            value = getattr(payload, field, None)
            if value is None:
                continue
            value = value.strip() or None if field != "name" else value.strip()
            if field == "domain" and value:
                value = value.lower()
                clash = (
                    self.db.query(Company)
                    .filter(
                        Company.tenant_id == tenant_id,
                        Company.domain == value,
                        Company.id != company.id,
                    )
                    .first()
                )
                if clash is not None:
                    raise HTTPException(
                        status_code=status.HTTP_409_CONFLICT,
                        detail=f"{clash.name} already has that domain.",
                    )
            current = getattr(company, field)
            if value != current:
                changes[field] = {"old": current, "new": value}
                setattr(company, field, value)
        if changes:
            AuditService(self.db).log_event(
                actor_id=actor.id,
                entity="Company",
                entity_id=company.id,
                action="update",
                changes=changes,
                tenant_id=tenant_id,
            )
            self.db.commit()
        self.db.refresh(company)
        return company

    def link(self, tenant_id: int, actor, company_id: int, contact_id: int, *, title=None, is_primary=False):
        """
        Put a contact at a company, creating the link or updating the one there.

        Marking the link primary clears the person's primary link at their other
        companies: the contact record shows one company first, and two firsts is
        a record that contradicts itself.
        """
        company = self.get(tenant_id, company_id)
        contact = (
            self.db.query(Contact)
            .filter(Contact.id == contact_id, Contact.tenant_id == tenant_id)
            .first()
        )
        if contact is None:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Contact not found")

        link = (
            self.db.query(ContactCompany)
            .filter(
                ContactCompany.tenant_id == tenant_id,
                ContactCompany.company_id == company.id,
                ContactCompany.contact_id == contact.id,
            )
            .first()
        )
        if link is None:
            link = ContactCompany(
                tenant_id=tenant_id,
                company_id=company.id,
                contact_id=contact.id,
                title=title,
                is_primary=is_primary,
            )
            self.db.add(link)
        else:
            link.title = title or link.title
            link.is_primary = is_primary or link.is_primary
        if is_primary:
            # One primary at a time on the person, not on the firm: the record
            # shows one company first, and two "firsts" is a record that
            # contradicts itself.
            self.db.query(ContactCompany).filter(
                ContactCompany.tenant_id == tenant_id,
                ContactCompany.contact_id == contact.id,
                ContactCompany.company_id != company.id,
            ).update({"is_primary": False})
        AuditService(self.db).log_event(
            actor_id=actor.id,
            entity="Company",
            entity_id=company.id,
            action="contact_linked",
            changes={"contact_id": {"old": None, "new": contact.id}},
            tenant_id=tenant_id,
        )
        self.db.commit()
        return link

    def unlink(self, tenant_id: int, actor, company_id: int, contact_id: int) -> None:
        """Remove the link, and write the audit row only when there was one to remove."""
        company = self.get(tenant_id, company_id)
        deleted = (
            self.db.query(ContactCompany)
            .filter(
                ContactCompany.tenant_id == tenant_id,
                ContactCompany.company_id == company.id,
                ContactCompany.contact_id == contact_id,
            )
            .delete()
        )
        if deleted:
            AuditService(self.db).log_event(
                actor_id=actor.id,
                entity="Company",
                entity_id=company.id,
                action="contact_unlinked",
                changes={"contact_id": {"old": contact_id, "new": None}},
                tenant_id=tenant_id,
            )
        self.db.commit()

    # --- the automatic half --------------------------------------------

    def link_by_domain(self, tenant_id: int, contact: Contact) -> Optional[Company]:
        """
        Put this contact at the company its address belongs to, if there is one.

        Never creates a company: a record invented from an email domain is a
        record nobody chose, and a workspace that finds a firm it never added
        stops trusting the list. Creating the company is a person's decision;
        attaching the person to one that exists is not.
        """
        domain = company_domain_for(contact.email)
        if domain is None:
            return None
        company = (
            self.db.query(Company)
            .filter(Company.tenant_id == tenant_id, Company.domain == domain)
            .first()
        )
        if company is None:
            return None
        already = (
            self.db.query(ContactCompany)
            .filter(
                ContactCompany.tenant_id == tenant_id,
                ContactCompany.contact_id == contact.id,
                ContactCompany.company_id == company.id,
            )
            .first()
        )
        if already is not None:
            return company
        self.db.add(
            ContactCompany(
                tenant_id=tenant_id,
                contact_id=contact.id,
                company_id=company.id,
                is_primary=True,
            )
        )
        self.db.commit()
        return company
