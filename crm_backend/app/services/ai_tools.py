# app/services/ai_tools.py
"""
Module: AI Query Tools
Context: Pod C - AI Access.

The fixed, typed list of questions the assistant is allowed to ask the database.

Design rules, and why:

- **Read only.** Every handler builds a SELECT. There is no write path here, so
  a wrong tool call can waste a query and cannot change a record.
- **The tenant comes from the caller, never from the model.** ``tenant_id`` is a
  positional argument every handler receives from the authenticated request.
  No tool schema has a tenant field, so the model cannot name one, and a
  ``tenant_id`` appearing in the arguments is rejected as unknown before a
  handler runs. Row level security is the second line, not the first.
- **Strict schemas.** ``additionalProperties`` is false and every property is
  described. Arguments are validated here as well as by the provider, because a
  tool call is untrusted input however it arrived.
- **A row cap.** Every handler returns at most ``MAX_ROWS`` rows and says when
  it cut the list short, so an answer can never be built from a truncated list
  the model believes is complete.
- **The numbers match the screens.** Where a service already answers the
  question (deals, leads), the tool calls it, so the assistant cannot drift
  from what the Deals screen shows.

Absent on purpose: no SQL, no free-text filter, no expression the model can
compose. Ten functions cover the questions people actually ask; anything
outside them is answered with "I cannot answer that from your records".
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from datetime import date, datetime, time, timedelta, timezone
from typing import Any, Callable, Dict, List, Optional

from sqlalchemy import func, or_, select
from sqlalchemy.orm import Session

from app.core.phones import normalise_phone, phone_forms
from app.core.roles import ROLE_VIEWER
from app.models.activity import Activity
from app.models.auth import User
from app.models.chat import ChatMessage, Conversation, Message
from app.services import deal_stages
from app.services.money import new_document_currency
from app.models.crm import Contact, Deal, DealStage, Lead
from app.services.money import credited_expression
from app.models.finance import Invoice, Payment
from app.models.tenant import Tenant

# One answer is read by a person in a chat panel. More rows than this is a
# spreadsheet, and the panel would show a number nobody can check.
MAX_ROWS = 25

# The stages are rows in the workspace now; app/services/deal_stages.py is the
# only thing that answers "which stages does this workspace have".
#: "issued" is what an invoice Lyxa itself issued carries. Leaving it out
#: here meant the assistant could not name the status, filter on it, or count
#: one as outstanding - so a workspace that issues its own invoices was told it
#: had nothing outstanding while the invoices sat there.
INVOICE_STATUSES = ("draft", "issued", "sent", "paid", "overdue", "cancelled")
#: The statuses that mean "this is owed to the workspace", from the one place
#: that defines them: an issued invoice and a part-paid one both still owe.
from app.core.invoice_status import OWED_STATUSES as OUTSTANDING_STATUSES  # noqa: E402

ISO_DATE = re.compile(r"^\d{4}-\d{2}-\d{2}$")


class ToolError(Exception):
    """The call cannot be made as asked. The message is shown to the caller."""


@dataclass
class ToolResult:
    """What a tool gives back: display rows, plus what the panel needs to show."""

    columns: List[str]
    rows: List[List[str]]
    summary: str
    truncated: bool = False
    note: Optional[str] = None
    # The human name for what ran, when the rows make a better one than the
    # tool's own label ("Priya's activity" rather than "this customer's activity").
    label: Optional[str] = None
    # One entry per row: the page in this app that opens that record, or None
    # where there is no page for it. A row never links somewhere the reader
    # cannot already go.
    links: List[Optional[str]] = field(default_factory=list)

    @property
    def row_count(self) -> int:
        """How many rows the panel will show."""
        return len(self.rows)


@dataclass(frozen=True)
class Tool:
    name: str
    description: str
    parameters: Dict[str, Any]
    handler: Callable[[Session, int, Dict[str, Any]], ToolResult]
    # What a person calls this, in words they use. The name above is the
    # function's, and it never reaches a screen: "contact_timeline" is our
    # vocabulary, not a salesperson's.
    label: str = "your records"
    # The module a tool belongs to. None means the assistant may use it in any
    # workspace: contacts, messages and the timeline are the product, not a
    # module. A tool whose module is switched off is never offered to the model
    # and is refused if it asks for it anyway.
    module: Optional[str] = None
    # Whether the answer is money that exists: invoiced, paid, owed. A viewer is
    # read-only and read-only does not include the ledger, so these are neither
    # offered to the model nor run for a viewer. Pipeline value and deal
    # estimates are deliberately not flagged: they are sales activity, not
    # billing, and a salesperson reads them all day.
    billing: bool = False


# ---------------------------------------------------------------------------
# Argument validation
# ---------------------------------------------------------------------------

def _check_value(name: str, spec: Dict[str, Any], value: Any) -> Any:
    kind = spec.get("type")
    if kind == "string":
        if not isinstance(value, str):
            raise ToolError(f"{name} must be a string")
        value = value.strip()
        if not value:
            raise ToolError(f"{name} must not be empty")
        if len(value) > spec.get("maxLength", 200):
            raise ToolError(f"{name} is longer than {spec.get('maxLength', 200)} characters")
        if "enum" in spec and value not in spec["enum"]:
            raise ToolError(f"{name} must be one of: {', '.join(spec['enum'])}")
        return value
    if kind == "integer":
        # bool is an int in Python; a model sending true for an id is a mistake.
        if isinstance(value, bool) or not isinstance(value, int):
            raise ToolError(f"{name} must be a whole number")
        if "minimum" in spec and value < spec["minimum"]:
            raise ToolError(f"{name} must be at least {spec['minimum']}")
        if "maximum" in spec and value > spec["maximum"]:
            raise ToolError(f"{name} must be at most {spec['maximum']}")
        return value
    if kind == "boolean":
        if not isinstance(value, bool):
            raise ToolError(f"{name} must be true or false")
        return value
    if kind == "array":
        if not isinstance(value, list):
            raise ToolError(f"{name} must be a list")
        if len(value) > 10:
            raise ToolError(f"{name} accepts at most 10 entries")
        item_spec = spec.get("items", {})
        return [_check_value(name, item_spec, item) for item in value]
    raise ToolError(f"{name} has an unsupported type")


def validate_arguments(tool: Tool, arguments: Any) -> Dict[str, Any]:
    """
    Check the model's arguments against the tool's own schema.

    Unknown keys are refused rather than ignored: a model that sends
    ``tenant_id`` or ``sql`` has gone off the list, and the call should fail
    where it can be seen.
    """
    if arguments is None:
        arguments = {}
    if not isinstance(arguments, dict):
        raise ToolError("arguments must be an object")

    properties = tool.parameters.get("properties", {})
    unknown = sorted(set(arguments) - set(properties))
    if unknown:
        raise ToolError(f"unknown argument(s): {', '.join(unknown)}")

    cleaned: Dict[str, Any] = {}
    for name, spec in properties.items():
        if name not in arguments or arguments[name] is None:
            continue
        cleaned[name] = _check_value(name, spec, arguments[name])

    for name in tool.parameters.get("required", []):
        if name not in cleaned:
            raise ToolError(f"missing required argument: {name}")

    return cleaned


# ---------------------------------------------------------------------------
# Small shared helpers
# ---------------------------------------------------------------------------

def _day(value: str, name: str) -> datetime:
    """A date argument as midnight UTC. Raises rather than guessing."""
    if not isinstance(value, str) or not ISO_DATE.match(value):
        raise ToolError(f"{name} must be a date written as YYYY-MM-DD")
    try:
        parsed = date.fromisoformat(value)
    except ValueError:
        raise ToolError(f"{name} is not a real date: {value}")
    return datetime.combine(parsed, time.min, tzinfo=timezone.utc)


def _money(cents: int) -> str:
    return f"{cents / 100:,.2f}"


def _amount(value: Any) -> str:
    """A Numeric amount (already in currency units) as a plain string."""
    return f"{float(value or 0):,.2f}"


def _stamp(value: Optional[datetime]) -> str:
    return value.strftime("%Y-%m-%d") if value else "—"


def _currency(db: Session, tenant_id: int) -> str:
    """The workspace's currency, from the one resolver every document uses."""
    return new_document_currency(db, tenant_id)


_CHANNEL_LABELS = {
    "email": "Email",
    "calendar": "Calendar",
    "note": "Note",
    "transcript": "Transcript",
    "whatsapp": "WhatsApp",
}


def _same_number(one: Optional[str], other: Optional[str]) -> bool:
    """
    Whether two spellings are the same phone number, both present.

    A missing number is not a match for another missing one: two records with
    nothing in them are not the same person, and saying "from them" on that
    basis labels a message with the wrong direction.
    """
    if not one or not other:
        return False
    return normalise_phone(one) == normalise_phone(other)


def _channel_label(channel: Optional[str]) -> str:
    return _CHANNEL_LABELS.get((channel or "").lower(), (channel or "Message").title())


def _sender_name(db: Session, tenant_id: int, contact: Contact, activity: Activity) -> str:
    """
    Who the activity was with, in words.

    The address on a message is an email or a phone number: real data, but not
    something a person reads at a glance. When it is the customer's own address
    it becomes their name, which is the only thing the column needs to say.
    """
    sender = _activity_sender(activity)
    if not sender or sender == "—":
        return "—"
    if contact.email and sender.lower() == contact.email.lower():
        return contact.name
    if contact.phone and _same_number(sender, contact.phone):
        return contact.name
    return sender


def _activity_sender(activity: Activity) -> str:
    """The counterparty on an activity, or the channel when there is none."""
    for person in activity.participants or []:
        if not isinstance(person, dict):
            continue
        role = str(person.get("role") or "").lower()
        if role in ("from", "organizer") and person.get("address"):
            return str(person["address"])
    for person in activity.participants or []:
        if isinstance(person, dict) and person.get("address"):
            return str(person["address"])
    return "—"


def _limit(args: Dict[str, Any]) -> int:
    return min(int(args.get("limit") or MAX_ROWS), MAX_ROWS)


def _cut(rows: List[List[str]]) -> tuple[List[List[str]], bool]:
    """Trim to the cap and report whether anything was dropped."""
    if len(rows) > MAX_ROWS:
        return rows[:MAX_ROWS], True
    return rows, False


def _owner_names(db: Session, tenant_id: int, ids: List[int]) -> Dict[int, str]:
    ids = [i for i in set(ids) if i]
    if not ids:
        return {}
    rows = (
        db.query(User.id, User.name, User.email)
        .filter(User.tenant_id == tenant_id, User.id.in_(ids))
        .all()
    )
    return {row.id: (row.name or row.email or f"User {row.id}") for row in rows}


def _contact_ids_with_deals(db: Session, tenant_id: int) -> List[int]:
    rows = (
        db.query(Lead.contact_id)
        .join(Deal, Deal.lead_id == Lead.id)
        .filter(Lead.tenant_id == tenant_id, Lead.contact_id.isnot(None))
        .distinct()
        .all()
    )
    return [row[0] for row in rows]


# ---------------------------------------------------------------------------
# Handlers. Each one receives the tenant from the authenticated request.
# ---------------------------------------------------------------------------

def _list_deals(db: Session, tenant_id: int, args: Dict[str, Any]) -> ToolResult:
    stages = [value for value in (args.get("stage") or []) if isinstance(value, str) and value.strip()]
    stage_rows = deal_stages.stages_for(db, tenant_id)
    stage_names = {row.id: row.name for row in stage_rows}
    query = (
        db.query(Deal, Lead)
        .join(Lead, Deal.lead_id == Lead.id)
        .filter(Deal.tenant_id == tenant_id, Lead.tenant_id == tenant_id)
    )
    if stages:
        wanted = [row.id for row in stage_rows if row.name.strip().lower() in {s.strip().lower() for s in stages}]
        if not wanted:
            # A stage name this workspace does not have is a refusal, not an empty
            # answer: "no deals" reads as a fact about the pipeline when the truth
            # is that the question used a word this business does not use.
            known = ", ".join(row.name for row in stage_rows)
            raise ToolError(
                f"This workspace has no stage called {', '.join(stages)}. "
                f"Its stages are: {known}."
            )
        query = query.filter(Deal.stage_id.in_(wanted))
    if args.get("owner_id"):
        query = query.filter(Deal.seller_id == args["owner_id"])
    if args.get("contact_id"):
        query = query.filter(Lead.contact_id == args["contact_id"])
    if args.get("created_from"):
        query = query.filter(Deal.created_at >= _day(args["created_from"], "created_from"))
    if args.get("created_to"):
        query = query.filter(
            Deal.created_at < _day(args["created_to"], "created_to") + timedelta(days=1)
        )

    rows = query.order_by(Deal.created_at.desc()).limit(_limit(args) + 1).all()
    owners = _owner_names(db, tenant_id, [deal.seller_id for deal, _lead in rows])

    out = [
        [
            str(deal.id),
            lead.name,
            stage_names.get(deal.stage_id, "—"),
            _money(deal.value_cents or 0),
            owners.get(deal.seller_id, "Unassigned"),
            _stamp(deal.created_at),
        ]
        for deal, lead in rows
    ]
    out, truncated = _cut(out)
    filters = []
    if stages:
        filters.append(f"stage in {', '.join(stages)}")
    if args.get("owner_id"):
        filters.append("one owner")
    if args.get("contact_id"):
        filters.append("one contact")
    if args.get("created_from") or args.get("created_to"):
        filters.append("a date range")
    summary = f"{len(out)} deals" + (f" ({'; '.join(filters)})" if filters else "") + "."
    return ToolResult(
        columns=["Deal", "Customer", "Stage", "Value", "Owner", "Created"],
        rows=out,
        summary=summary,
        truncated=truncated,
    )


def _summary_rows(db: Session, tenant_id: int, group_by: str, only_open: bool):
    """Count and value of deals, grouped by stage or by owner."""
    if group_by == "stage":
        query = (
            db.query(
                DealStage.name.label("bucket"),
                func.count(Deal.id),
                func.coalesce(func.sum(Deal.value_cents), 0),
            )
            .join(DealStage, DealStage.id == Deal.stage_id)
            .filter(Deal.tenant_id == tenant_id, DealStage.tenant_id == tenant_id)
        )
        if only_open:
            query = query.filter(DealStage.is_closed.is_(False))
        return query.group_by(DealStage.name).order_by(func.count(Deal.id).desc()).all()

    query = (
        db.query(
            func.coalesce(User.name, User.email, "Unassigned").label("bucket"),
            func.count(Deal.id),
            func.coalesce(func.sum(Deal.value_cents), 0),
        )
        .outerjoin(User, Deal.seller_id == User.id)
        .filter(Deal.tenant_id == tenant_id)
    )
    if only_open:
        query = query.filter(
            ~Deal.stage_id.in_(deal_stages.closed_stage_ids(db, tenant_id))
        )
    return query.group_by("bucket").order_by(func.count(Deal.id).desc()).all()


def _deals_summary(db: Session, tenant_id: int, args: Dict[str, Any]) -> ToolResult:
    group_by = args.get("group_by") or "stage"
    rows = _summary_rows(db, tenant_id, group_by, only_open=False)
    out = [[str(bucket or "Unassigned"), str(count), _money(int(value or 0))] for bucket, count, value in rows]
    label = "Stage" if group_by == "stage" else "Owner"
    return ToolResult(
        columns=[label, "Deals", "Value"],
        rows=out,
        summary=f"{sum(int(r[1]) for r in out)} deals across {len(out)} {label.lower()}s.",
    )


def _pipeline_value(db: Session, tenant_id: int, args: Dict[str, Any]) -> ToolResult:
    group_by = args.get("group_by") or "stage"
    rows = _summary_rows(db, tenant_id, group_by, only_open=True)
    out = [[str(bucket or "Unassigned"), str(count), _money(int(value or 0))] for bucket, count, value in rows]
    label = "Stage" if group_by == "stage" else "Owner"
    total = sum(int(value or 0) for _b, _c, value in rows)
    return ToolResult(
        columns=[label, "Open deals", "Value"],
        rows=out,
        summary=f"{len(out)} {label.lower()}s open, {_money(total)} in total.",
        note="Open means a stage other than won or lost.",
    )


def _revenue_for_period(db: Session, tenant_id: int, args: Dict[str, Any]) -> ToolResult:
    basis = args.get("basis") or "cash"
    start = _day(args["date_from"], "date_from")
    end = _day(args["date_to"], "date_to") + timedelta(days=1)
    if end <= start:
        raise ToolError("date_to must be on or after date_from")

    note = None
    if basis == "cash":
        rows = (
            db.query(Invoice.currency, func.sum(Payment.amount), func.count(Payment.id))
            .join(Invoice, Payment.invoice_id == Invoice.id)
            .filter(
                Payment.tenant_id == tenant_id,
                Invoice.tenant_id == tenant_id,
                Payment.payment_date >= start,
                Payment.payment_date < end,
            )
            .group_by(Invoice.currency)
            .all()
        )
        out = [[(currency or _currency(db, tenant_id)), _amount(total), str(count)] for currency, total, count in rows]
        label = "Cash received"
        note = "Cash is dated by when the payment was recorded."
    elif basis == "invoiced":
        rows = (
            db.query(Invoice.currency, func.sum(Invoice.total_amount), func.count(Invoice.id))
            .filter(
                Invoice.tenant_id == tenant_id,
                Invoice.created_at >= start,
                Invoice.created_at < end,
                Invoice.status != "cancelled",
            )
            .group_by(Invoice.currency)
            .all()
        )
        out = [[(currency or _currency(db, tenant_id)), _amount(total), str(count)] for currency, total, count in rows]
        label = "Invoiced"
        note = "Invoiced is dated by when the invoice was raised, and leaves out cancelled invoices."
    elif basis == "won":
        count, value = (
            db.query(func.count(Deal.id), func.coalesce(func.sum(Deal.value_cents), 0))
            .filter(
                Deal.tenant_id == tenant_id,
                Deal.stage_id.in_(deal_stages.won_stage_ids(db, tenant_id)),
                Deal.created_at >= start,
                Deal.created_at < end,
            )
            .one()
        )
        out = [[_currency(db, tenant_id), _money(int(value or 0)), str(int(count or 0))]]
        label = "Won"
        note = "Deals record no close date, so a won deal is dated by when it was created."
    else:
        raise ToolError("basis must be cash, invoiced or won")

    return ToolResult(
        columns=["Currency", "Amount", "Entries"],
        rows=out,
        summary=f"{label} between {args['date_from']} and {args['date_to']}.",
        note=note,
    )


def _list_contacts(db: Session, tenant_id: int, args: Dict[str, Any]) -> ToolResult:
    query = db.query(Contact).filter(Contact.tenant_id == tenant_id)
    search = args.get("search")
    if search:
        like = f"%{search}%"
        query = query.filter(
            or_(Contact.name.ilike(like), Contact.email.ilike(like), Contact.phone.ilike(like))
        )
    if args.get("has_deals") is not None:
        linked = _contact_ids_with_deals(db, tenant_id) or [-1]
        query = query.filter(
            Contact.id.in_(linked) if args["has_deals"] else ~Contact.id.in_(linked)
        )

    contacts = query.order_by(Contact.created_at.desc()).limit(_limit(args) + 1).all()
    ids = [c.id for c in contacts]
    counts: Dict[int, int] = {}
    if ids:
        counts = {
            row[0]: row[1]
            for row in db.query(Lead.contact_id, func.count(Deal.id))
            .join(Deal, Deal.lead_id == Lead.id)
            .filter(Lead.tenant_id == tenant_id, Lead.contact_id.in_(ids))
            .group_by(Lead.contact_id)
            .all()
        }
    out = [
        [c.name, c.email or "—", c.phone or "—", str(counts.get(c.id, 0)), _stamp(c.created_at)]
        for c in contacts
    ]
    # The contacts page opens one contact with ?contact=<id>, so a row can go
    # there. Built here rather than in the panel: the server knows which record
    # the row is, and a row that links nowhere is a row nobody can act on.
    links: List[Optional[str]] = [f"/contacts?contact={c.id}" for c in contacts]
    out, truncated = _cut(out)
    return ToolResult(
        columns=["Contact", "Email", "Phone", "Deals", "Added"],
        rows=out,
        links=links,
        summary=f"{len(out)} contacts" + (f" matching “{search}”" if search else "") + ".",
        truncated=truncated,
    )


def _list_leads(db: Session, tenant_id: int, args: Dict[str, Any]) -> ToolResult:
    query = db.query(Lead).filter(Lead.tenant_id == tenant_id)
    if args.get("status"):
        query = query.filter(Lead.status == args["status"])
    if args.get("owner_id"):
        query = query.filter(Lead.owner_id == args["owner_id"])
    if args.get("created_from"):
        query = query.filter(Lead.created_at >= _day(args["created_from"], "created_from"))
    if args.get("created_to"):
        query = query.filter(
            Lead.created_at < _day(args["created_to"], "created_to") + timedelta(days=1)
        )

    leads = query.order_by(Lead.created_at.desc()).limit(_limit(args) + 1).all()
    owners = _owner_names(db, tenant_id, [lead.owner_id for lead in leads])
    out = [
        [
            lead.name,
            lead.status or "new",
            owners.get(lead.owner_id, "Unassigned"),
            lead.email or lead.phone or "—",
            _stamp(lead.created_at),
        ]
        for lead in leads
    ]
    links: List[Optional[str]] = [f"/pipeline?lead={lead.id}" for lead in leads]
    out, truncated = _cut(out)
    return ToolResult(
        columns=["Lead", "Status", "Owner", "Contact", "Added"],
        rows=out,
        links=links,
        summary=f"{len(out)} leads"
        + (f" with status {args['status']}" if args.get("status") else "")
        + ".",
        truncated=truncated,
    )


def _list_invoices(db: Session, tenant_id: int, args: Dict[str, Any]) -> ToolResult:
    query = (
        db.query(Invoice, Contact)
        .outerjoin(Contact, Invoice.contact_id == Contact.id)
        .filter(Invoice.tenant_id == tenant_id)
    )
    statuses = args.get("status") or []
    if statuses:
        query = query.filter(Invoice.status.in_(statuses))
    if args.get("due_before"):
        query = query.filter(Invoice.due_date < _day(args["due_before"], "due_before"))
    if args.get("due_after"):
        query = query.filter(
            Invoice.due_date >= _day(args["due_after"], "due_after") + timedelta(days=1)
        )
    if args.get("overdue_only"):
        query = query.filter(
            Invoice.due_date < datetime.now(timezone.utc),
            Invoice.status.in_(OUTSTANDING_STATUSES),
        )

    invoices = query.order_by(Invoice.due_date.asc().nullslast()).limit(_limit(args) + 1).all()
    out = [
        [
            str(invoice.id),
            contact.name if contact else "—",
            invoice.status or "draft",
            f"{_amount(invoice.total_amount)} {invoice.currency or _currency(db, tenant_id)}",
            _stamp(invoice.due_date),
        ]
        for invoice, contact in invoices
    ]
    out, truncated = _cut(out)
    return ToolResult(
        columns=["Invoice", "Customer", "Status", "Amount", "Due"],
        rows=out,
        summary=f"{len(out)} invoices" + (" overdue" if args.get("overdue_only") else "") + ".",
        truncated=truncated,
    )


def _unpaid_total(db: Session, tenant_id: int, args: Dict[str, Any]) -> ToolResult:
    paid = (
        db.query(Payment.invoice_id.label("invoice_id"), func.sum(Payment.amount).label("paid"))
        .filter(Payment.tenant_id == tenant_id)
        .group_by(Payment.invoice_id)
        .subquery()
    )
    query = (
        db.query(
            Invoice.currency,
            func.coalesce(
                func.sum(
                    Invoice.total_amount
                    - func.coalesce(paid.c.paid, 0)
                    - credited_expression(Invoice)
                ),
                0,
            ),
            func.count(Invoice.id),
        )
        .outerjoin(paid, paid.c.invoice_id == Invoice.id)
        .filter(Invoice.tenant_id == tenant_id, Invoice.status.in_(OUTSTANDING_STATUSES))
    )
    if args.get("contact_id"):
        query = query.filter(Invoice.contact_id == args["contact_id"])

    rows = query.group_by(Invoice.currency).all()
    out = [
        [(currency or _currency(db, tenant_id)), _amount(total), str(count)]
        for currency, total, count in rows
    ]
    return ToolResult(
        columns=["Currency", "Unpaid", "Invoices"],
        rows=out,
        summary=f"{sum(int(r[2]) for r in out)} unpaid invoices.",
        note="Unpaid means sent or overdue, minus any payments recorded against the invoice. Drafts are not counted.",
    )


def _name_the_senders(db: Session, tenant_id: int, rows: List[List[str]]) -> List[List[str]]:
    """
    Replace an address with the customer's name, where the address is theirs.

    A row that says "+919800000002" makes the reader translate; a row that says
    "Priya Sharma" does not. An address that matches no customer is left alone,
    because it is then the best label there is.
    """
    addresses = {row[2] for row in rows if len(row) > 2 and row[2] and row[2] != "—"}
    if not addresses:
        return rows
    # Every spelling of each address: the activity holds the number as it
    # arrived, the contact holds it canonical, and the two are one person.
    wanted: set[str] = set()
    for address in addresses:
        wanted |= phone_forms(address)
        wanted.add(address)
    names: Dict[str, str] = {}
    for contact in (
        db.query(Contact)
        .filter(
            Contact.tenant_id == tenant_id,
            or_(Contact.phone.in_(wanted), Contact.email.in_(addresses)),
        )
        .all()
    ):
        if contact.phone:
            names[contact.phone] = contact.name
            names[normalise_phone(contact.phone)] = contact.name
        if contact.email:
            names[contact.email] = contact.name
    def _name_for(address: str) -> str:
        return names.get(address) or names.get(normalise_phone(address)) or address

    return [
        [row[0], row[1], _name_for(row[2]) if len(row) > 2 else "", row[3]]
        for row in rows
    ]


def _search_messages(db: Session, tenant_id: int, args: Dict[str, Any]) -> ToolResult:
    """
    Search every channel at once.

    The retrieval service embeds the query and looks in one table that holds
    vectors for chat messages and for captured email, calendar, notes and
    transcripts, so the answer does not depend on which channel the words
    arrived by. It ranks by vector with a provider or without one, and the note
    says which path it took.
    """
    term = args["query"]
    limit = _limit(args)
    contact_id = args.get("contact_id")

    from app.services.retrieval_service import RetrievalService

    result = RetrievalService(db).search(
        tenant_id=tenant_id, query=term, contact_id=contact_id, limit=limit
    )
    result.rows = _name_the_senders(db, tenant_id, result.rows)
    summary = f"{len(result.rows)} matches for \u201c{term}\u201d."
    if result.mode == "text":
        summary += " Matched on words, not meaning."
    return ToolResult(
        columns=["Date", "Channel", "Who", "Message"],
        rows=result.rows,
        summary=summary,
        truncated=result.truncated,
        note=result.note,
    )


def _who_opened_pages(db: Session, tenant_id: int, args: Dict[str, Any]) -> ToolResult:
    """
    Who has been looking, and how often.

    The assistant's answer to "who opened the price page three times this week"
    is the same evidence the screen shows: a name, a count, and when they were
    last there. No score, no ranking by intent, no verdict - a person reads the
    count and decides what it means.
    """
    from app.services import page_views

    path = args.get("path") or None
    min_views = int(args.get("min_views") or 1)
    days = int(args.get("days") or 7)
    rows = page_views.who_opened(db, tenant_id, path=path, min_views=min_views, days=days)
    if not rows:
        what = f"{path} " if path else "any page "
        return ToolResult(
            columns=["Customer", "Views", "First seen", "Last seen"],
            rows=[],
            summary=f"Nobody has opened {what}{min_views} or more times in the last {days} days.",
        )
    return ToolResult(
        columns=["Customer", "Views", "First seen", "Last seen"],
        rows=[
            [row["name"], str(row["views"]), _stamp(row["first_seen"]), _stamp(row["last_seen"])]
            for row in rows
        ],
        summary=(
            f"{len(rows)} customer{'s' if len(rows) != 1 else ''} opened "
            f"{path or 'a page'} {min_views} or more times in the last {days} days."
        ),
    )


def _contact_timeline(db: Session, tenant_id: int, args: Dict[str, Any]) -> ToolResult:
    contact_id = args["contact_id"]
    contact = db.query(Contact).filter(Contact.id == contact_id, Contact.tenant_id == tenant_id).first()
    if contact is None:
        return ToolResult(
            columns=["Date", "Kind", "What", "Detail"],
            rows=[],
            summary=f"No contact {contact_id} in this workspace.",
        )

    entries: List[tuple] = []
    deals = (
        db.query(Deal, Lead)
        .join(Lead, Deal.lead_id == Lead.id)
        .filter(Deal.tenant_id == tenant_id, Lead.contact_id == contact_id)
        .all()
    )
    owners = _owner_names(db, tenant_id, [deal.seller_id for deal, _lead in deals if deal.seller_id])
    stage_names = {row.id: row.name for row in deal_stages.stages_for(db, tenant_id)}
    for deal, _lead in deals:
        entries.append(
            (
                deal.created_at,
                [
                    "Deal",
                    f"{stage_names.get(deal.stage_id, '—')} · {_money(deal.value_cents or 0)}",
                    owners.get(deal.seller_id, "—"),
                ],
            )
        )

    for invoice in (
        db.query(Invoice)
        .filter(Invoice.tenant_id == tenant_id, Invoice.contact_id == contact_id)
        .all()
    ):
        entries.append(
            (
                invoice.created_at,
                [
                    "Invoice",
                    f"{invoice.status or 'draft'} · {_amount(invoice.total_amount)} {invoice.currency or ''}".strip(),
                    f"due {invoice.due_date.date().isoformat()}" if invoice.due_date else "—",
                ],
            )
        )

    for message in (
        db.query(Message)
        .filter(Message.tenant_id == tenant_id, Message.contact_id == contact_id)
        .all()
    ):
        entries.append(
            (
                message.created_at,
                ["SMS", (message.text or "")[:160], f"from {contact.name}" if _same_number(message.from_number, contact.phone) else f"to {contact.name}"],
            )
        )

    if contact.phone:
        for chat in (
            db.query(ChatMessage)
            .join(Conversation, ChatMessage.conversation_id == Conversation.id)
            .filter(ChatMessage.tenant_id == tenant_id, Conversation.customer_number.in_(phone_forms(contact.phone)))
            .all()
        ):
            entries.append(
                (
                    chat.created_at,
                    [
                        "WhatsApp",
                        (chat.text or "")[:160],
                        f"from {contact.name}" if _same_number(chat.from_number, contact.phone) else f"to {contact.name}",
                    ],
                )
            )

    for activity in (
        db.query(Activity)
        .filter(Activity.tenant_id == tenant_id, Activity.contact_id == contact_id)
        .all()
    ):
        entries.append(
            (
                activity.occurred_at,
                [
                    _channel_label(activity.channel),
                    (activity.subject or (activity.body or "")[:160] or "(no subject)"),
                    _sender_name(db, tenant_id, contact, activity),
                ],
            )
        )

    entries.sort(key=lambda item: item[0] or datetime.min.replace(tzinfo=timezone.utc), reverse=True)
    out = [
        [_stamp(when), kind, detail, extra]
        for when, (kind, detail, extra) in entries[: MAX_ROWS + 1]
    ]
    out, truncated = _cut(out)
    return ToolResult(
        columns=["Date", "Kind", "What", "Who or when"],
        rows=out,
        label=f"{contact.name}'s activity",
        summary=f"{len(out)} entries for {contact.name}.",
        truncated=truncated,
    )


# ---------------------------------------------------------------------------
# The list. Ten functions, no more.
# ---------------------------------------------------------------------------

_DATE = {"type": "string", "description": "A calendar date written as YYYY-MM-DD.", "maxLength": 10}

TOOL_LIST: List[Tool] = [
    Tool(
        name="list_deals",
        description=(
            "List individual deals with their customer, stage, value, owner and creation date. "
            "Use for questions naming deals, asking who owns what, or which deals are in a stage. "
            "Values are in the workspace's currency."
        ),
        parameters={
            "type": "object",
            "properties": {
                "stage": {
                    "type": "array",
                    "description": (
                        "Only deals in these stages, by the names this workspace uses. "
                        "Omit for every stage."
                    ),
                    "items": {"type": "string"},
                },
                "owner_id": {"type": "integer", "description": "Only deals owned by this user id.", "minimum": 1},
                "contact_id": {"type": "integer", "description": "Only deals for this customer.", "minimum": 1},
                "created_from": {**_DATE, "description": "Only deals created on or after this date."},
                "created_to": {**_DATE, "description": "Only deals created on or before this date."},
                "limit": {"type": "integer", "description": "How many deals to return.", "minimum": 1, "maximum": MAX_ROWS},
            },
            "required": [],
            "additionalProperties": False,
        },
        handler=_list_deals,
        label="your deals",
        module="deals",
    ),
    Tool(
        name="deals_summary",
        description=(
            "Count and total value of deals grouped by stage or by owner, across every stage. "
            "Use for 'how many deals', 'how much is in each stage', 'how is the team doing'."
        ),
        parameters={
            "type": "object",
            "properties": {
                "group_by": {"type": "string", "enum": ["stage", "owner"], "description": "Group the deals by stage or by owner."},
                "created_from": {**_DATE, "description": "Only deals created on or after this date."},
                "created_to": {**_DATE, "description": "Only deals created on or before this date."},
            },
            "required": [],
            "additionalProperties": False,
        },
        handler=_deals_summary,
        label="your deals, grouped",
        module="deals",
    ),
    Tool(
        name="pipeline_value",
        description=(
            "Open pipeline: deals not yet won or lost, counted and valued, grouped by stage or by owner. "
            "Use for 'what is in the pipeline', 'how much is open', 'pipeline by owner'."
        ),
        parameters={
            "type": "object",
            "properties": {
                "group_by": {"type": "string", "enum": ["stage", "owner"], "description": "Group the open deals by stage or by owner."},
            },
            "required": [],
            "additionalProperties": False,
        },
        handler=_pipeline_value,
        label="your open pipeline",
        module="deals",
    ),
    Tool(
        name="revenue_for_period",
        description=(
            "Revenue over a date range, in three bases. cash = payments received in the period. "
            "invoiced = invoices raised in the period, cancelled ones left out. "
            "won = deals marked won in the period. Each currency is returned separately, "
            "because different currencies cannot be added together."
        ),
        parameters={
            "type": "object",
            "properties": {
                "basis": {"type": "string", "enum": ["cash", "invoiced", "won"], "description": "Which measure of revenue to use."},
                "date_from": {**_DATE, "description": "First day of the period, inclusive."},
                "date_to": {**_DATE, "description": "Last day of the period, inclusive."},
            },
            "required": ["basis", "date_from", "date_to"],
            "additionalProperties": False,
        },
        handler=_revenue_for_period,
        label="your revenue",
        module="finance",
        billing=True,
    ),
    Tool(
        name="list_contacts",
        description=(
            "List customers, optionally filtered by a name, email or phone search, or by whether they "
            "have any deal. Use for 'who are my customers', 'find the contact called ...'."
        ),
        parameters={
            "type": "object",
            "properties": {
                "search": {"type": "string", "description": "Text to match in the name, email or phone.", "maxLength": 100},
                "has_deals": {"type": "boolean", "description": "True for only customers with at least one deal, false for only those without."},
                "limit": {"type": "integer", "description": "How many contacts to return.", "minimum": 1, "maximum": MAX_ROWS},
            },
            "required": [],
            "additionalProperties": False,
        },
        handler=_list_contacts,
        label="your contacts",
    ),
    Tool(
        name="list_leads",
        description=(
            "List leads with their status, owner and contact details. Use for 'new leads', "
            "'leads for ...', 'what came in this week'. Leads carry no source field."
        ),
        parameters={
            "type": "object",
            "properties": {
                "status": {"type": "string", "enum": ["new", "contacted", "qualified", "converted"], "description": "Only leads with this status."},
                "owner_id": {"type": "integer", "description": "Only leads owned by this user id.", "minimum": 1},
                "created_from": {**_DATE, "description": "Only leads created on or after this date."},
                "created_to": {**_DATE, "description": "Only leads created on or before this date."},
                "limit": {"type": "integer", "description": "How many leads to return.", "minimum": 1, "maximum": MAX_ROWS},
            },
            "required": [],
            "additionalProperties": False,
        },
        handler=_list_leads,
        label="your leads",
        module="leads",
    ),
    Tool(
        name="list_invoices",
        description=(
            "List invoices with customer, status, amount and due date. Use for 'unpaid invoices', "
            "'what is overdue', 'what is due this week'."
        ),
        parameters={
            "type": "object",
            "properties": {
                "status": {
                    "type": "array",
                    "description": "Only invoices with these statuses.",
                    "items": {"type": "string", "enum": list(INVOICE_STATUSES)},
                },
                "due_before": {**_DATE, "description": "Only invoices due before this date."},
                "due_after": {**_DATE, "description": "Only invoices due after this date."},
                "overdue_only": {"type": "boolean", "description": "Only invoices past their due date and not paid."},
                "limit": {"type": "integer", "description": "How many invoices to return.", "minimum": 1, "maximum": MAX_ROWS},
            },
            "required": [],
            "additionalProperties": False,
        },
        handler=_list_invoices,
        label="your invoices",
        module="finance",
        billing=True,
    ),
    Tool(
        name="unpaid_total",
        description=(
            "The total still owed on invoices, per currency, with a count. Use for 'how much are we owed', "
            "'what is outstanding'. Unpaid means sent or overdue, minus payments already recorded."
        ),
        parameters={
            "type": "object",
            "properties": {
                "contact_id": {"type": "integer", "description": "Only this customer's invoices.", "minimum": 1},
            },
            "required": [],
            "additionalProperties": False,
        },
        handler=_unpaid_total,
        label="what you are owed",
        module="finance",
        billing=True,
    ),
    Tool(
        name="search_messages",
        description=(
            "Search the text of everything captured in the workspace: SMS, WhatsApp, email, "
            "calendar events, notes and call transcripts. Use for 'what did they say about ...', "
            "'find the message about ...', 'what did they ask for on the call'. "
            "Only what has been captured is searchable; nothing is read from a mailbox."
        ),
        parameters={
            "type": "object",
            "properties": {
                "query": {"type": "string", "description": "Words to look for in the message text.", "maxLength": 100},
                "contact_id": {"type": "integer", "description": "Only messages with this customer.", "minimum": 1},
                "limit": {"type": "integer", "description": "How many messages to return.", "minimum": 1, "maximum": MAX_ROWS},
            },
            "required": ["query"],
            "additionalProperties": False,
        },
        handler=_search_messages,
        label="what was said",
        module="inbox",
    ),
    Tool(
        name="contact_timeline",
        description=(
            "Everything recorded about one customer in date order: their deals, invoices, SMS, "
            "WhatsApp messages, emails, meetings, notes and transcripts. Use for 'tell me about "
            "this customer', 'what is the history here', 'what have we discussed with them'."
        ),
        parameters={
            "type": "object",
            "properties": {
                "contact_id": {"type": "integer", "description": "The customer's id.", "minimum": 1},
            },
            "required": ["contact_id"],
            "additionalProperties": False,
        },
        handler=_contact_timeline,
        label="this customer's activity",
    ),
    Tool(
        name="who_opened_pages",
        description=(
            "Who has been looking at the shop's own website: each customer, how many times they "
            "opened a page, and when they were last there. Use for 'who opened the price page', "
            "'who keeps coming back', 'who looked at us this week'. It reports counts, not scores."
        ),
        parameters={
            "type": "object",
            "properties": {
                "path": {"type": "string", "description": "The page path, such as /price. Omit for every page."},
                "min_views": {"type": "integer", "description": "Only people with at least this many views.", "minimum": 1, "maximum": 100},
                "days": {"type": "integer", "description": "How many days back to look.", "minimum": 1, "maximum": 365},
            },
            "required": [],
            "additionalProperties": False,
        },
        handler=_who_opened_pages,
        label="who has been looking",
    ),
]

TOOLS: Dict[str, Tool] = {tool.name: tool for tool in TOOL_LIST}


def tools_for(db: Session, tenant_id: int, role: Optional[str] = None) -> List[Tool]:
    """
    The tools this workspace can actually use.

    A workspace without deals has no pipeline, so the model is never offered a
    function that would report on one. Offering it and refusing the call would
    leave the model describing a pipeline it cannot see, which is the failure
    this filter exists to prevent.
    """
    from app.services.module_service import enabled_modules

    enabled = enabled_modules(db, tenant_id)
    return [
        tool
        for tool in TOOL_LIST
        if (tool.module is None or tool.module in enabled)
        and not (tool.billing and role == ROLE_VIEWER)
    ]


def tool_specs(db: Session = None, tenant_id: Optional[int] = None, role: Optional[str] = None) -> List[Dict[str, Any]]:
    """
    The function list in the shape the provider expects.

    With a workspace, only that workspace's tools. Without one (a test, a
    schema dump) every tool, because there is no workspace to ask.
    """
    tools = TOOL_LIST if db is None or tenant_id is None else tools_for(db, tenant_id)
    return [
        {
            "type": "function",
            "function": {
                "name": tool.name,
                "description": tool.description,
                "parameters": tool.parameters,
            },
        }
        for tool in tools
    ]


def run_tool(
    name: str,
    db: Session,
    tenant_id: int,
    arguments: Any,
    role: Optional[str] = None,
) -> ToolResult:
    """
    Validate and run one tool.

    ``tenant_id`` comes from the authenticated request and is passed positionally.
    It is not part of any schema, so the model has no way to influence it.
    """
    tool = TOOLS.get(name)
    if tool is None:
        raise ToolError(f"there is no function called {name}")
    if tool.billing and role == ROLE_VIEWER:
        # Named, and with the way out: a bare denial leaves the person with a
        # question they cannot answer from the screen they are on.
        raise ToolError(
            "A viewer cannot read billing, so this answer is not available to your "
            "role. Ask a workspace admin to change your role, or ask a member to run it."
        )
    if tool.module is not None:
        from app.services.module_service import is_enabled

        if not is_enabled(db, tenant_id, tool.module):
            # The model should never have been offered this, but a stale
            # conversation or a hand-written call can still ask for it.
            raise ToolError("this workspace does not have that module")
    cleaned = validate_arguments(tool, arguments)
    result = tool.handler(db, tenant_id, cleaned)
    # Every result knows what to call itself, so no screen has to print the
    # function's name to say where an answer came from.
    if result.label is None:
        result.label = tool.label
    return result
