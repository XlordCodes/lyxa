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

from app.core.phones import normalise_phone, phone_forms
from app.services import deal_stages
from app.services.money import new_document_currency
from app.services.audit_service import AuditService
from sqlalchemy import func
from sqlalchemy.orm import Session

ENTITIES = ("contacts", "companies", "deals")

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
    # A deal hangs from a customer. The file names the customer; this import
    # finds the one already here and refuses the row if there is none, rather
    # than inventing a customer to hang the deal on.
    "deals": {
        "customer": ("customer", "contact", "contactemail", "email", "client", "account", "company"),
        "value": ("value", "amount", "dealvalue", "valueamount", "price"),
        "stage": ("stage", "status", "dealdstage", "phase"),
    },
}

REQUIRED = {"contacts": ("name",), "companies": ("name",), "deals": ("customer", "value")}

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
        # Canonical, so a file row typed "09600000001" is recognised as the
        # contact already held as "+919600000001" instead of imported twice.
        keys.append(f"phone:{normalise_phone(values['phone']) or _digits(values['phone'])}")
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
    from app.models.crm import Contact, Deal, DealStage

    index: Dict[str, int] = {}
    if entity == "contacts":
        for contact_id, email, phone in db.query(Contact.id, Contact.email, Contact.phone).filter(
            Contact.tenant_id == tenant_id
        ):
            if email:
                index.setdefault(f"email:{email.lower()}", contact_id)
            if phone:
                for spelling in phone_forms(phone):
                    index.setdefault(f"phone:{spelling}", contact_id)
    elif entity == "deals":
        for deal_id, lead_id, value_cents, stage in db.query(
            Deal.id, Deal.lead_id, Deal.value_cents, DealStage.name
        ).outerjoin(DealStage, DealStage.id == Deal.stage_id).filter(Deal.tenant_id == tenant_id):
            index.setdefault(f"deal:{lead_id}:{int(value_cents)}:{(stage or '').lower()}", deal_id)
    else:
        for company_id, name, domain in db.query(Company.id, Company.name, Company.domain).filter(
            Company.tenant_id == tenant_id
        ):
            if domain:
                index.setdefault(f"domain:{_normalise_domain(domain)}", company_id)
            if name:
                index.setdefault(f"name:{name.lower()}", company_id)
    return index


def _validate(
    entity: str, values: Dict[str, str], stages: Optional[List[str]] = None
) -> Optional[str]:
    """
    Why this row cannot be imported, or None when it can.

    ``stages`` is the workspace's own stage names. A file that says "site visit"
    imports when the business has a stage by that name, which is the point of the
    stages being rows now.
    """
    if stages is None:
        stages = [name for name, *_rest in deal_stages.DEFAULT_STAGES]
    for field in REQUIRED[entity]:
        if not values.get(field):
            return f"no {field}"
    if entity == "contacts":
        email = values.get("email")
        if email and not _EMAIL.match(email):
            return "That is not an email address"
        phone = values.get("phone")
        if phone and len(_digits(phone)) < 6:
            return "That is not a phone number"
        if not email and not phone:
            return "no email or phone, so there is no way to reach this person"
    if entity == "companies":
        domain = values.get("domain")
        if domain and "." not in _normalise_domain(domain):
            return f"'{domain}' is not a website address"
    if entity == "deals":
        cents = parse_money_cents(values.get("value", ""))
        if cents is None:
            return f"'{values.get('value')}' is not an amount"
        if cents <= 0:
            return "a deal needs a value above zero"
        wanted = (values.get("stage") or "").strip()
        if wanted and wanted.lower() not in [name.lower() for name in stages]:
            return (
                f"'{wanted}' is not a stage in this workspace. "
                f"Use one of: {', '.join(stages)}"
            )
    return None


# The stages are rows now; see app/services/deal_stages.py.

_MONEY = re.compile(r"-?\d+(?:\.\d+)?")


def parse_money_cents(text: str) -> Optional[int]:
    """
    An amount in cents from whatever the cell holds.

    "1,200.50", "1200", "1200.5" and "1 200,50" all mean money; anything with no
    digits in it does not. A comma before two trailing digits is read as a
    decimal comma, because that is what it is in half of the world.
    """
    raw = _clean(text)
    if not raw:
        return None
    raw = raw.replace(" ", "").replace("\u00a0", "")
    if re.fullmatch(r"-?\d{1,3}(?:\.\d{3})+(?:,\d{1,2})?", raw) or re.fullmatch(r"-?\d+,\d{1,2}", raw):
        raw = raw.replace(".", "").replace(",", ".")
    else:
        raw = raw.replace(",", "")
    match = _MONEY.search(raw)
    if not match:
        return None
    return int(round(float(match.group(0)) * 100))


def _deal_key(values: Dict[str, str], lead_id: int) -> List[str]:
    cents = parse_money_cents(values.get("value", "")) or 0
    stage = (values.get("stage") or "new").strip().lower()
    return [f"deal:{lead_id}:{cents}:{stage}"]


def _lead_for(db: Session, tenant_id: int, customer: str):
    """
    The lead a deal belongs to, found by the customer the row names.

    An address matches a lead's own email or the email of the contact the lead
    is for; anything else is matched against those names. No match means the row
    is refused: creating the customer here would be guessing at who they are.
    """
    from app.models.crm import Contact, Lead

    text = _clean(customer)
    if not text:
        return None
    if "@" in text:
        lead = (
            db.query(Lead)
            .filter(Lead.tenant_id == tenant_id, func.lower(Lead.email) == text.lower())
            .first()
        )
        if lead is not None:
            return lead
        contact = (
            db.query(Contact)
            .filter(Contact.tenant_id == tenant_id, func.lower(Contact.email) == text.lower())
            .first()
        )
    else:
        contact = (
            db.query(Contact)
            .filter(Contact.tenant_id == tenant_id, func.lower(Contact.name) == text.lower())
            .first()
        )
        if contact is None:
            return db.query(Lead).filter(Lead.tenant_id == tenant_id, func.lower(Lead.name) == text.lower()).first()
    if contact is None:
        return None
    return (
        db.query(Lead)
        .filter(Lead.tenant_id == tenant_id, Lead.contact_id == contact.id)
        .order_by(Lead.id)
        .first()
    )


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
    stage_names = (
        [stage.name for stage in deal_stages.stages_for(db, tenant_id)]
        if entity == "deals"
        else None
    )
    seen: Dict[str, int] = {}
    decisions: List[Dict[str, Any]] = []

    for position, row in enumerate(rows):
        values = map_row(entity, row, mapping)
        problem = _validate(entity, values, stage_names)
        if problem:
            decisions.append({
                "row": position + 1,
                "action": "invalid",
                "reason": problem,
                "name": values.get("name") or values.get("email") or "",
            })
            continue

        if entity == "deals":
            lead = _lead_for(db, tenant_id, values.get("customer", ""))
            if lead is None:
                decisions.append({
                    "row": position + 1,
                    "action": "invalid",
                    "reason": f"no customer in this business matches '{values.get('customer')}'",
                    "name": values.get("customer") or "",
                })
                continue
            values["lead_id"] = str(lead.id)

        keys = (
            _contact_key(values) if entity == "contacts"
            else _company_key(values) if entity == "companies"
            else _deal_key(values, int(values["lead_id"]))
        )
        matched = next((existing[key] for key in keys if key in existing), None)
        if matched is not None:
            decisions.append({
                "row": position + 1,
                "action": "duplicate",
                "reason": "already in this business",
                "matched_id": matched,
                "name": values.get("name") or "",
            })
            continue
        in_file = next((seen[key] for key in keys if key in seen), None)
        if in_file is not None:
            decisions.append({
                "row": position + 1,
                "action": "duplicate",
                "reason": f"same person or business as row {in_file} of this file",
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
            "name": values.get("name") or values.get("customer") or "",
        })
    return decisions


def summarise(decisions: List[Dict[str, Any]]) -> Dict[str, int]:
    """How many rows the import would create, skip as duplicates, and refuse."""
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
    from app.models.crm import Contact, Deal, DealStage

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
        elif entity == "deals":
            stage_row = deal_stages.stage_named(db, tenant_id, values.get("stage") or "")
            if stage_row is None:
                stage_row = deal_stages.default_stage(db, tenant_id)
            deal = Deal(
                tenant_id=tenant_id,
                lead_id=int(values["lead_id"]),
                value_cents=parse_money_cents(values["value"]) or 0,
                # The same resolver every other new document uses: an imported
                # deal is a deal, and its value is in the workspace's money at the
                # moment it arrives.
                currency=new_document_currency(db, tenant_id),
                stage_id=stage_row.id if stage_row is not None else None,
                seller_id=owner_id,
            )
            db.add(deal)
            db.flush()
            # An imported deal used to arrive with no history at all: the board
            # showed a deal worth 1,200 and nothing said where it came from. It
            # gets the same rows the product writes for itself - a create, and a
            # close when the file says it is already won or lost - so the trail
            # reads the same whether the deal came from a drag or a spreadsheet.
            audit = AuditService(db)
            audit.log_event(
                actor_id=owner_id,
                entity="Deal",
                entity_id=deal.id,
                action="create",
                changes={
                    "lead_id": {"old": None, "new": deal.lead_id},
                    "value_cents": {"old": None, "new": deal.value_cents},
                    "stage": {"old": None, "new": stage_row.name if stage_row else None},
                    "source": {"old": None, "new": "import"},
                },
                meta={"lead_id": deal.lead_id},
                tenant_id=tenant_id,
            )
            if stage_row is not None and stage_row.is_closed:
                audit.log_event(
                    actor_id=owner_id,
                    entity="Deal",
                    entity_id=deal.id,
                    action="close",
                    changes={
                        "stage": {"old": stage_row.name, "new": stage_row.name},
                        "value_cents": {"old": deal.value_cents, "new": deal.value_cents},
                    },
                    meta={"lead_id": deal.lead_id},
                    tenant_id=tenant_id,
                )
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
