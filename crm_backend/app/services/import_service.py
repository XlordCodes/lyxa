# app/services/import_service.py
"""
Importing a spreadsheet, and saying what actually happened to each row.

Two things make an import trustworthy. The first is a preview: the person sees
what will be created, what is already here and what will be refused, before
anything is written. The second is that the answer after the write is the same
list, not a cheerful count: every row that was skipped is reported with the
reason, so nobody has to diff a spreadsheet against a screen to find out what
did not land.

A row is a duplicate when the workspace already has that customer or that firm:
a contact by email or phone, a company by domain or by name. That is the same
rule the product applies when somebody types a record by hand, so importing a
list twice cannot quietly double the workspace.
"""

import re
from typing import Any, Dict, Iterable, List, Optional

from sqlalchemy import func
from sqlalchemy.orm import Session

ENTITIES = ("contacts", "companies")

# What a column can be called in somebody's spreadsheet, per field. Compared
# lowercased with spaces, underscores and dashes removed, so "E-mail Address"
# and "email_address" both land on email.
FIELD_ALIASES: Dict[str, Dict[str, tuple]] = {
    "contacts": {
        "name": ("name", "fullname", "contact", "contactname", "customername", "person"),
        "email": ("email", "emailaddress", "mail", "workemail"),
        "phone": ("phone", "phonenumber", "mobile", "mobilenumber", "cell", "whatsapp", "contactnumber"),
        "title": ("title", "jobtitle", "role", "position"),
        "company": ("company", "companyname", "organisation", "organization", "firm", "account"),
        "source": ("source", "leadsource", "channel"),
    },
    "companies": {
        "name": ("name", "company", "companyname", "organisation", "organization", "account", "firm"),
        "domain": ("domain", "website", "url", "web", "site", "companydomain"),
        "notes": ("notes", "note", "description", "comments"),
    },
}

REQUIRED = {"contacts": ("name",), "companies": ("name",)}

_EMAIL = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")


class UnknownEntity(ValueError):
    def __init__(self, entity: str):
        super().__init__(f"'{entity}' is not something this imports. Use one of: {', '.join(ENTITIES)}.")


def _slug(value: str) -> str:
    return re.sub(r"[^a-z0-9]", "", value.lower())


def _clean(value: Any) -> str:
    return "" if value is None else str(value).strip()


def _digits(value: str) -> str:
    return re.sub(r"\D", "", value)


def _normalise_domain(value: str) -> str:
    """A registrable-looking domain from whatever was pasted in the cell."""
    text = _clean(value).lower()
    text = re.sub(r"^[a-z]+://", "", text)
    text = text.split("/")[0]
    if text.startswith("www."):
        text = text[4:]
    return text


def map_row(entity: str, row: Dict[str, Any], mapping: Optional[Dict[str, str]] = None) -> Dict[str, str]:
    """
    One spreadsheet row, in this product's field names.

    ``mapping`` is the person's own decision (field -> their column name) and
    wins over the aliases, because a column called "Name" may well be the
    company's name in a list of firms.
    """
    mapping = mapping or {}
    fields = FIELD_ALIASES[entity]
    by_column = {_slug(key): value for key, value in row.items()}
    values: Dict[str, str] = {}
    for field in fields:
        chosen = mapping.get(field)
        if chosen is not None:
            values[field] = _clean(by_column.get(_slug(chosen), ""))
            continue
        for alias in fields[field]:
            if alias in by_column:
                values[field] = _clean(by_column[alias])
                break
        else:
            values[field] = ""
    return values


def _contact_key(values: Dict[str, str]) -> List[str]:
    keys = []
    if values.get("email"):
        keys.append(f"email:{values['email'].lower()}")
    if values.get("phone"):
        keys.append(f"phone:{_digits(values['phone'])}")
    return keys


def _company_key(values: Dict[str, str]) -> List[str]:
    keys = []
    if values.get("domain"):
        keys.append(f"domain:{_normalise_domain(values['domain'])}")
    if values.get("name"):
        keys.append(f"name:{values['name'].lower()}")
    return keys


def _existing_index(db: Session, tenant_id: int, entity: str) -> Dict[str, int]:
    """Every key the workspace already holds, mapped to the row that holds it."""
    from app.models.company import Company
    from app.models.crm import Contact

    index: Dict[str, int] = {}
    if entity == "contacts":
        for contact_id, email, phone in db.query(Contact.id, Contact.email, Contact.phone).filter(
            Contact.tenant_id == tenant_id
        ):
            if email:
                index.setdefault(f"email:{email.lower()}", contact_id)
            if phone:
                index.setdefault(f"phone:{_digits(phone)}", contact_id)
    else:
        for company_id, name, domain in db.query(Company.id, Company.name, Company.domain).filter(
            Company.tenant_id == tenant_id
        ):
            if domain:
                index.setdefault(f"domain:{_normalise_domain(domain)}", company_id)
            if name:
                index.setdefault(f"name:{name.lower()}", company_id)
    return index


def _validate(entity: str, values: Dict[str, str]) -> Optional[str]:
    """Why this row cannot be imported, or None when it can."""
    for field in REQUIRED[entity]:
        if not values.get(field):
            return f"no {field}"
    if entity == "contacts":
        email = values.get("email")
        if email and not _EMAIL.match(email):
            return f"'{email}' is not an email address"
        phone = values.get("phone")
        if phone and len(_digits(phone)) < 6:
            return f"'{phone}' is not a phone number"
        if not email and not phone:
            return "no email or phone, so there is no way to reach this person"
    if entity == "companies":
        domain = values.get("domain")
        if domain and "." not in _normalise_domain(domain):
            return f"'{domain}' is not a website address"
    return None


def review(
    db: Session, tenant_id: int, entity: str, rows: Iterable[Dict[str, Any]],
    mapping: Optional[Dict[str, str]] = None,
) -> List[Dict[str, Any]]:
    """
    What would happen to each row. No writes.

    The same function backs the preview and the commit, so the list somebody
    approved is the list that gets applied.
    """
    if entity not in ENTITIES:
        raise UnknownEntity(entity)

    existing = _existing_index(db, tenant_id, entity)
    seen: Dict[str, int] = {}
    decisions: List[Dict[str, Any]] = []

    for position, row in enumerate(rows):
        values = map_row(entity, row, mapping)
        problem = _validate(entity, values)
        if problem:
            decisions.append({
                "row": position + 1,
                "action": "invalid",
                "reason": problem,
                "name": values.get("name") or values.get("email") or "",
            })
            continue

        keys = _contact_key(values) if entity == "contacts" else _company_key(values)
        matched = next((existing[key] for key in keys if key in existing), None)
        if matched is not None:
            decisions.append({
                "row": position + 1,
                "action": "duplicate",
                "reason": "already in this workspace",
                "matched_id": matched,
                "name": values.get("name") or "",
            })
            continue
        in_file = next((seen[key] for key in keys if key in seen), None)
        if in_file is not None:
            decisions.append({
                "row": position + 1,
                "action": "duplicate",
                "reason": f"same person or firm as row {in_file} of this file",
                "matched_row": in_file,
                "name": values.get("name") or "",
            })
            continue

        for key in keys:
            seen[key] = position + 1
        decisions.append({
            "row": position + 1,
            "action": "create",
            "values": values,
            "name": values.get("name") or "",
        })
    return decisions


def summarise(decisions: List[Dict[str, Any]]) -> Dict[str, int]:
    counts = {"create": 0, "duplicate": 0, "invalid": 0}
    for decision in decisions:
        counts[decision["action"]] += 1
    return counts


def _company_for(db: Session, tenant_id: int, name_or_domain: str):
    from app.models.company import Company

    text = _clean(name_or_domain)
    if not text:
        return None
    domain = _normalise_domain(text)
    return (
        db.query(Company)
        .filter(
            Company.tenant_id == tenant_id,
            func.lower(Company.name) == text.lower(),
        )
        .first()
        or db.query(Company)
        .filter(Company.tenant_id == tenant_id, func.lower(Company.domain) == domain)
        .first()
    )


def apply(
    db: Session, tenant_id: int, owner_id: int, entity: str, decisions: List[Dict[str, Any]]
) -> Dict[str, int]:
    """
    Write the rows the review said would be created. One transaction.

    Returns the counts, plus how many contacts were linked to a company that was
    already in the workspace.
    """
    from app.models.company import Company, ContactCompany
    from app.models.crm import Contact

    created = linked = 0
    for decision in decisions:
        if decision["action"] != "create":
            continue
        values = decision["values"]
        if entity == "contacts":
            contact = Contact(
                tenant_id=tenant_id,
                name=values["name"],
                email=values.get("email") or None,
                phone=values.get("phone") or None,
                source=values.get("source") or "import",
                owner_id=owner_id,
            )
            db.add(contact)
            db.flush()
            company = _company_for(db, tenant_id, values.get("company", ""))
            if company is not None:
                db.add(
                    ContactCompany(
                        tenant_id=tenant_id,
                        contact_id=contact.id,
                        company_id=company.id,
                        title=values.get("title") or None,
                        is_primary=True,
                    )
                )
                linked += 1
        else:
            db.add(
                Company(
                    tenant_id=tenant_id,
                    name=values["name"],
                    domain=_normalise_domain(values.get("domain", "")) or None,
                    website=values.get("domain") or None,
                    notes=values.get("notes") or None,
                )
            )
        created += 1
    db.commit()
    counts = summarise(decisions)
    counts["created"] = created
    counts["linked_to_company"] = linked
    return counts
