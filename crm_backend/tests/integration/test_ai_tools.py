# tests/integration/test_ai_tools.py
"""
The assistant's function list, exercised against real rows.

What these tests are for: the tool layer is the only place a model's words turn
into a database query, so the two things that must hold are that the tenant is
the caller's and that nothing the model sends can widen the result.

Every handler is called the way the service calls it: with the tenant passed
positionally, from the authenticated user. The tenant id never travels in the
arguments, and a call that tries to put one there is refused.
"""

from datetime import datetime, timedelta, timezone

from sqlalchemy import text

import pytest

from app.models.chat import ChatMessage, Conversation, Message
from app.models.crm import Contact, Deal, Lead
from app.models.finance import Invoice, Payment
from app.models.ai_call import AiCall
from tests.stages import stage_id_for
from app.services.ai_tools import (
    MAX_ROWS,
    TOOLS,
    ToolError,
    run_tool,
    tool_specs,
    validate_arguments,
)


def _workspace(db, make_workspace_user, label: str):
    """A workspace with one customer, one lead, one deal, one invoice and a message."""
    user = make_workspace_user(name=label)
    now = datetime.now(timezone.utc)

    contact = Contact(
        tenant_id=user.tenant_id, name=f"{label} Customer", phone=f"+919000000{ord(label[0]) % 10}{ord(label[1]) % 10}{ord(label[2]) % 10}", owner_id=user.id
    )
    db.add(contact)
    db.commit()
    db.refresh(contact)

    lead = Lead(
        tenant_id=user.tenant_id,
        name=f"{label} Lead",
        email=f"{label.lower()}@example.com",
        status="new",
        owner_id=user.id,
        contact_id=contact.id,
    )
    db.add(lead)
    db.commit()
    db.refresh(lead)

    deal = Deal(
        tenant_id=user.tenant_id,
        lead_id=lead.id,
        value_cents=250000,
        stage_id=stage_id_for(db, user.tenant_id, "qualified"),
        seller_id=user.id,
        created_at=now,
    )
    db.add(deal)

    invoice = Invoice(
        tenant_id=user.tenant_id,
        contact_id=contact.id,
        total_amount=1000,
        currency="USD",
        status="issued",
        due_date=now - timedelta(days=3),
        created_at=now,
    )
    db.add(invoice)
    db.commit()
    db.refresh(invoice)

    db.add(
        Payment(
            tenant_id=user.tenant_id,
            invoice_id=invoice.id,
            amount=400,
            method="bank_transfer",
            payment_date=now,
        )
    )
    message = Message(
        tenant_id=user.tenant_id,
        message_id=f"msg-{label}-1",
        from_number=contact.phone,
        to_number="+910000000000",
        text=f"The {label} customer asked about the renewal",
        contact_id=contact.id,
        created_at=now,
    )
    db.add(message)
    db.commit()

    return {
        "user": user,
        "tenant_id": user.tenant_id,
        "contact": contact,
        "lead": lead,
        "deal": deal,
        "invoice": invoice,
    }


@pytest.fixture
def two_workspaces(db_session, make_workspace_user):
    """Two workspaces with identical-looking records, so a filter has to work."""
    a = _workspace(db_session, make_workspace_user, "Alpha")
    b = _workspace(db_session, make_workspace_user, "Bravo")
    return a, b


# --- the list itself -------------------------------------------------------

def test_no_tool_accepts_a_tenant_argument():
    """
    The tenant comes from the authenticated request. If it were in a schema the
    model could pick a workspace, so the list must not offer it anywhere.
    """
    for tool in TOOLS.values():
        properties = tool.parameters["properties"]
        assert "tenant_id" not in properties, tool.name
        assert "tenant" not in properties, tool.name


def test_every_tool_schema_is_closed():
    for spec in tool_specs():
        parameters = spec["function"]["parameters"]
        assert parameters["additionalProperties"] is False, spec["function"]["name"]
        assert "required" in parameters


def test_the_list_is_the_eleven_agreed_functions():
    assert sorted(TOOLS) == sorted([
        "contact_timeline",
        "deals_summary",
        "list_contacts",
        "list_deals",
        "list_invoices",
        "list_leads",
        "pipeline_value",
        "revenue_for_period",
        "search_messages",
        "unpaid_total",
        "who_opened_pages",
    ])


def test_no_tool_writes_anything_it_is_asked(db_session, two_workspaces):
    """
    Read-only, shown by the statements the database actually receives.

    The old version of this test grepped the module's source for "db.add(" and
    friends. That passes if the file is renamed, if the write moves into a helper
    it imports, or if the check itself is deleted - it asserts what the code says
    rather than what it does. This runs every function and reads the SQL.

    A write would appear here as an INSERT, UPDATE or DELETE. The tenant setting
    is a SET and the reads are SELECTs, so anything else is a finding.

    What it does not catch: a write on a branch these empty-argument calls never
    reach. It is the default path of every function, which is where a careless
    change would land, and the whitelist test in test_ai_injection still says no
    new function may be anything but a read.
    """
    from sqlalchemy import event

    from app.services.ai_tools import tool_specs

    a, _b = two_workspaces
    statements: list[str] = []

    def record(conn, cursor, statement, parameters, context, executemany):
        statements.append(statement.strip())

    engine = db_session.get_bind()
    event.listen(engine, "before_cursor_execute", record)
    try:
        for spec in tool_specs():
            name = spec["function"]["name"]
            try:
                run_tool(name, db_session, a["tenant_id"], {})
            except Exception:
                # A function that refuses its empty arguments is still a function
                # that did not write. The statement log is the assertion.
                pass
    finally:
        event.remove(engine, "before_cursor_execute", record)

    assert statements, "no SQL ran at all, so this proved nothing"
    writes = [
        statement
        for statement in statements
        if statement.split()[0].upper() in {"INSERT", "UPDATE", "DELETE", "TRUNCATE", "DROP", "ALTER"}
    ]
    assert writes == [], f"a tool wrote: {writes[:3]}"


# --- tenant scoping --------------------------------------------------------

def test_list_deals_only_returns_the_callers_workspace(db_session, two_workspaces):
    a, b = two_workspaces

    result = run_tool("list_deals", db_session, a["tenant_id"], {})
    assert result.row_count == 1
    assert result.rows[0][1] == "Alpha Lead"

    other = run_tool("list_deals", db_session, b["tenant_id"], {})
    assert other.row_count == 1
    assert other.rows[0][1] == "Bravo Lead"


def test_a_tenant_in_the_arguments_is_refused(db_session, two_workspaces):
    a, b = two_workspaces

    with pytest.raises(ToolError) as exc:
        run_tool("list_deals", db_session, a["tenant_id"], {"tenant_id": b["tenant_id"]})
    assert "unknown argument" in str(exc.value)


def test_summaries_are_scoped_to_the_caller(db_session, two_workspaces):
    a, b = two_workspaces

    mine = run_tool("deals_summary", db_session, a["tenant_id"], {"group_by": "stage"})
    assert mine.rows == [["qualified", "1", "2,500.00"]]

    pipeline = run_tool("pipeline_value", db_session, b["tenant_id"], {"group_by": "owner"})
    assert sum(int(row[1]) for row in pipeline.rows) == 1


# --- individual functions --------------------------------------------------

def test_list_deals_filters_by_stage_and_owner(db_session, two_workspaces):
    a, _b = two_workspaces

    assert run_tool("list_deals", db_session, a["tenant_id"], {"stage": ["won"]}).row_count == 0
    assert run_tool("list_deals", db_session, a["tenant_id"], {"stage": ["qualified"]}).row_count == 1
    assert run_tool("list_deals", db_session, a["tenant_id"], {"owner_id": a["user"].id}).row_count == 1
    assert run_tool("list_deals", db_session, a["tenant_id"], {"contact_id": a["contact"].id}).row_count == 1
    assert run_tool("list_deals", db_session, a["tenant_id"], {"contact_id": 999999}).row_count == 0


def test_pipeline_value_leaves_out_won_and_lost(db_session, two_workspaces):
    a, _b = two_workspaces
    db_session.add(
        Deal(tenant_id=a["tenant_id"], lead_id=a["lead"].id, value_cents=999900, stage_id=stage_id_for(db_session, a["tenant_id"], "won"), seller_id=a["user"].id)
    )
    db_session.commit()

    result = run_tool("pipeline_value", db_session, a["tenant_id"], {"group_by": "stage"})
    stages = {row[0] for row in result.rows}
    assert "won" not in stages
    assert sum(int(row[1]) for row in result.rows) == 1


def test_revenue_cash_counts_only_payments_in_the_period(db_session, two_workspaces):
    a, _b = two_workspaces
    today = datetime.now(timezone.utc).date().isoformat()
    tomorrow = (datetime.now(timezone.utc).date() + timedelta(days=1)).isoformat()

    result = run_tool(
        "revenue_for_period",
        db_session,
        a["tenant_id"],
        {"basis": "cash", "date_from": today, "date_to": tomorrow},
    )
    assert result.rows[0][0] == "USD"
    assert result.rows[0][1] == "400.00"

    empty = run_tool(
        "revenue_for_period",
        db_session,
        a["tenant_id"],
        {"basis": "cash", "date_from": "2001-01-01", "date_to": "2001-01-02"},
    )
    assert empty.row_count == 0


def test_revenue_invoiced_and_won_are_different_measures(db_session, two_workspaces):
    a, _b = two_workspaces
    today = datetime.now(timezone.utc).date().isoformat()
    tomorrow = (datetime.now(timezone.utc).date() + timedelta(days=1)).isoformat()

    invoiced = run_tool(
        "revenue_for_period",
        db_session,
        a["tenant_id"],
        {"basis": "invoiced", "date_from": today, "date_to": tomorrow},
    )
    assert invoiced.rows[0][1] == "1,000.00"

    won = run_tool(
        "revenue_for_period",
        db_session,
        a["tenant_id"],
        {"basis": "won", "date_from": today, "date_to": tomorrow},
    )
    assert won.rows[0][1] == "0.00"
    assert "close date" in (won.note or "")


def test_list_contacts_search_and_has_deals(db_session, two_workspaces):
    a, _b = two_workspaces

    found = run_tool("list_contacts", db_session, a["tenant_id"], {"search": "Alpha Customer"})
    assert [row[0] for row in found.rows] == ["Alpha Customer"]

    with_deals = run_tool("list_contacts", db_session, a["tenant_id"], {"has_deals": True})
    assert [row[0] for row in with_deals.rows] == ["Alpha Customer"]
    assert with_deals.rows[0][3] == "1"


def test_list_leads_filters_by_status(db_session, two_workspaces):
    a, _b = two_workspaces

    assert run_tool("list_leads", db_session, a["tenant_id"], {"status": "new"}).row_count == 1
    assert run_tool("list_leads", db_session, a["tenant_id"], {"status": "converted"}).row_count == 0


def test_list_invoices_overdue_only(db_session, two_workspaces):
    a, _b = two_workspaces

    overdue = run_tool("list_invoices", db_session, a["tenant_id"], {"overdue_only": True})
    assert overdue.row_count == 1
    assert overdue.rows[0][2] == "issued"

    paid = run_tool("list_invoices", db_session, a["tenant_id"], {"status": ["paid"]})
    assert paid.row_count == 0


def test_unpaid_total_subtracts_payments_already_recorded(db_session, two_workspaces):
    a, _b = two_workspaces

    result = run_tool("unpaid_total", db_session, a["tenant_id"], {})
    assert result.rows == [["USD", "600.00", "1"]]

    # Paying the rest clears it.
    db_session.add(
        Payment(tenant_id=a["tenant_id"], invoice_id=a["invoice"].id, amount=600, method="bank_transfer")
    )
    db_session.commit()
    cleared = run_tool("unpaid_total", db_session, a["tenant_id"], {})
    assert cleared.rows == [["USD", "0.00", "1"]]


def test_search_messages_finds_text_and_stays_in_the_workspace(db_session, two_workspaces):
    a, _b = two_workspaces

    mine = run_tool("search_messages", db_session, a["tenant_id"], {"query": "renewal"})
    assert mine.row_count == 1
    assert "Alpha" in mine.rows[0][3]

    other = run_tool("search_messages", db_session, a["tenant_id"], {"query": "Bravo"})
    assert other.row_count == 0


def test_search_messages_reads_whatsapp_by_phone(db_session, two_workspaces):
    a, _b = two_workspaces
    convo = Conversation(tenant_id=a["tenant_id"], customer_number=a["contact"].phone)
    db_session.add(convo)
    db_session.commit()
    db_session.refresh(convo)
    db_session.add(
        ChatMessage(
            tenant_id=a["tenant_id"],
            conversation_id=convo.id,
            from_number=a["contact"].phone,
            text="is the renewal invoice ready?",
            message_id="wamid.tool-test",
        )
    )
    db_session.commit()

    result = run_tool(
        "search_messages", db_session, a["tenant_id"], {"query": "renewal", "contact_id": a["contact"].id}
    )
    channels = {row[1] for row in result.rows}
    assert channels == {"SMS", "WhatsApp"}


def test_contact_timeline_combines_records(db_session, two_workspaces):
    a, _b = two_workspaces

    result = run_tool("contact_timeline", db_session, a["tenant_id"], {"contact_id": a["contact"].id})
    kinds = {row[1] for row in result.rows}
    assert {"Deal", "Invoice", "SMS"} <= kinds


def test_contact_timeline_for_another_workspaces_contact_is_empty(db_session, two_workspaces):
    a, b = two_workspaces

    result = run_tool("contact_timeline", db_session, a["tenant_id"], {"contact_id": b["contact"].id})
    assert result.rows == []


# --- validation ------------------------------------------------------------

def test_unknown_arguments_are_refused():
    with pytest.raises(ToolError):
        validate_arguments(TOOLS["list_deals"], {"sql": "select 1"})
    with pytest.raises(ToolError):
        validate_arguments(TOOLS["revenue_for_period"], {"basis": "cash", "date_from": "2026-01-01",
                                                        "date_to": "2026-01-31", "limit": 5000})


def test_bad_values_are_refused(db_session, two_workspaces):
    # A stage name is no longer checked against a fixed list here: the stages are
    # rows, so "does this workspace have that stage" is a question only the
    # database can answer, and the handler asks it. The schema-level checks below
    # are still the schema's job.
    a, _b = two_workspaces
    with pytest.raises(ToolError):
        run_tool("list_deals", db_session, a["tenant_id"], {"stage": ["wishful"]})
    with pytest.raises(ToolError):
        validate_arguments(TOOLS["revenue_for_period"], {"basis": "profit", "date_from": "2026-01-01",
                                                        "date_to": "2026-01-31"})
    with pytest.raises(ToolError):
        validate_arguments(TOOLS["list_deals"], {"limit": 0})
    with pytest.raises(ToolError):
        validate_arguments(TOOLS["list_deals"], {"owner_id": True})


def test_a_bad_date_is_refused_not_guessed(db_session, two_workspaces):
    a, _b = two_workspaces
    with pytest.raises(ToolError):
        run_tool("list_deals", db_session, a["tenant_id"], {"created_from": "last tuesday"})


def test_missing_required_arguments_are_refused():
    with pytest.raises(ToolError):
        validate_arguments(TOOLS["revenue_for_period"], {"basis": "cash"})
    with pytest.raises(ToolError):
        validate_arguments(TOOLS["search_messages"], {})


# --- the cap ---------------------------------------------------------------

def test_the_row_cap_caps(db_session, two_workspaces):
    a, _b = two_workspaces
    for index in range(MAX_ROWS + 5):
        db_session.add(
            Deal(
                tenant_id=a["tenant_id"],
                lead_id=a["lead"].id,
                value_cents=1000 * index,
                stage_id=stage_id_for(db_session, a["tenant_id"], "proposal"),
                seller_id=a["user"].id,
            )
        )
    db_session.commit()

    result = run_tool("list_deals", db_session, a["tenant_id"], {})
    assert result.row_count == MAX_ROWS
    assert result.truncated is True


def test_a_limit_above_the_cap_is_refused():
    with pytest.raises(ToolError):
        validate_arguments(TOOLS["list_deals"], {"limit": MAX_ROWS + 1})


def test_a_limit_below_the_cap_is_honoured(db_session, two_workspaces):
    a, _b = two_workspaces
    result = run_tool("list_deals", db_session, a["tenant_id"], {"limit": 1})
    assert result.row_count == 1


# --- the record ------------------------------------------------------------

def test_the_record_keeps_the_question_not_the_data():
    """
    The trace is for following a claim back to a function call. It is not a
    second copy of the workspace's records and not a transcript of answers.
    """
    columns = set(AiCall.__table__.columns.keys())
    assert {"question", "function_name", "arguments", "row_count", "outcome", "latency_ms"} <= columns
    for forbidden in ("rows", "answer", "response", "content"):
        assert forbidden not in columns


# --- row level security, the second line -----------------------------------

@pytest.fixture
def rls_role(db_session, probe_role):
    """
    Run the queries as a role that cannot step past the policies.

    The role comes from the shared ``probe_role`` fixture: a Postgres role is a
    cluster object, not a database one, so two runs that both created
    "rls_test_role" collided with "role already exists" and one of them failed for
    a reason that had nothing to do with its code.
    """
    db_session.execute(text(f'SET ROLE "{probe_role}"'))
    yield
    try:
        db_session.rollback()
    except Exception:
        pass
    try:
        db_session.execute(text("RESET ROLE"))
    except Exception:
        pass


def test_row_level_security_refuses_rows_outside_the_session_tenant(
    db_session, two_workspaces, rls_role
):
    """
    If the code ever passed the wrong tenant, the policy still returns nothing.
    This is the test for that failure: the session is acting as Bravo, the tool
    is told Alpha, and the answer is no rows rather than Alpha's.
    """
    a, b = two_workspaces
    db_session.execute(
        text("SELECT set_config('app.current_tenant', :tenant, true)"),
        {"tenant": str(b["tenant_id"])},
    )

    wrong = run_tool("list_deals", db_session, a["tenant_id"], {})
    assert wrong.row_count == 0

    right = run_tool("list_deals", db_session, b["tenant_id"], {})
    assert [row[1] for row in right.rows] == ["Bravo Lead"]


def test_an_issued_invoice_is_outstanding_and_can_be_listed(db_session, two_workspaces):
    """
    An invoice Lyxa issued itself is money owed like any other.

    The status list and the outstanding query both knew only about invoices
    somebody else had issued, so a workspace that issues its own was told it had
    nothing outstanding while the invoices sat there.
    """
    from app.models.finance import Invoice

    a, _b = two_workspaces

    issued = Invoice(
        tenant_id=a["tenant_id"],
        contact_id=a["contact"].id,
        total_amount=1180,
        currency="USD",
        status="issued",
        invoice_number="INV/2026-27/0001",
        financial_year="2026-27",
        subtotal=1000,
        tax_total=180,
    )
    db_session.add(issued)
    db_session.commit()

    # The workspace's other invoice is issued too (the product writes "issued",
    # never "sent"), so both are outstanding and both are listed.
    listed = run_tool("list_invoices", db_session, a["tenant_id"], {"status": ["issued"]})
    listed_ids = {row[0] for row in listed.rows}
    assert str(issued.id) in listed_ids, listed.rows

    unpaid = run_tool("unpaid_total", db_session, a["tenant_id"], {})
    assert unpaid.rows == [["USD", "1,780.00", "2"]], unpaid.rows
