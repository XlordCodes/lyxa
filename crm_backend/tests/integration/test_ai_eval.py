# tests/integration/test_ai_eval.py
"""
A fixed set of questions the assistant has to keep answering the same way.

This is a regression eval, not a quality score. Each case says: given this
workspace and this question, the model asks for this function with these
arguments, and the answer must come back in this shape - this status, this
function, this many rows, this text. A change to the prompt, the tool list, the
argument validation or the answer rules that breaks one of them fails here
instead of showing up as a strange answer next week.

What it does not test: whether the model picks the right function on its own.
The model is stubbed, so the choice is written into the case. That part of the
quality is the 30-question eval that runs against the real provider, which needs
a key this environment does not have; this file is the half that can run on every
change without one.
"""

import json
from datetime import datetime, timezone
from decimal import Decimal
from types import SimpleNamespace

import pytest
from httpx import AsyncClient

from app.core.config import settings
from app.models.crm import Contact, Deal, Lead
from app.models.finance import Invoice
from tests.stages import stage_id_for

pytestmark = pytest.mark.asyncio


# --- a scripted model -------------------------------------------------------


def _tool_call(name, arguments, call_id="call_1"):
    return SimpleNamespace(
        choices=[
            SimpleNamespace(
                message=SimpleNamespace(
                    content=None,
                    tool_calls=[
                        SimpleNamespace(
                            id=call_id,
                            type="function",
                            function=SimpleNamespace(name=name, arguments=json.dumps(arguments)),
                        )
                    ],
                )
            )
        ]
    )


def _says(content):
    return SimpleNamespace(
        choices=[SimpleNamespace(message=SimpleNamespace(content=content, tool_calls=[]))]
    )


class _Stub:
    def __init__(self, script):
        self.script = list(script)
        self.chat = SimpleNamespace(completions=SimpleNamespace(create=self._create))

    def _create(self, **kwargs):
        if not self.script:
            raise AssertionError("the model was called more times than the case allows")
        return self.script.pop(0)


@pytest.fixture
def model(monkeypatch):
    monkeypatch.setattr(settings, "OPENAI_API_KEY", "sk-test-not-a-real-key")

    def _install(*script):
        client = _Stub(script)
        monkeypatch.setattr("app.services.ai_query_service.build_client", lambda: client)
        return client

    return _install


@pytest.fixture
def workspace(db_session, make_workspace_user):
    """
    One small workspace, the same one for every case.

    Three customers, one of them with a deal, one lead, one invoice with a
    payment. Enough that "who are my customers" and "what is unpaid" have a real
    answer, and small enough to read in the assertions.
    """
    user = make_workspace_user(name="Eval")
    customers = []
    for index, name in enumerate(("Asha Rao", "Vikram Shah", "Meera Iyer"), start=1):
        contact = Contact(
            tenant_id=user.tenant_id,
            name=name,
            email=f"eval{index}@buyer.example",
            phone=f"+91940003000{index}",
            owner_id=user.id,
        )
        db_session.add(contact)
        db_session.commit()
        db_session.refresh(contact)
        customers.append(contact)

    lead = Lead(
        tenant_id=user.tenant_id,
        name="Asha Lead",
        status="new",
        owner_id=user.id,
        contact_id=customers[0].id,
    )
    db_session.add(lead)
    db_session.commit()
    db_session.refresh(lead)

    deal = Deal(
        tenant_id=user.tenant_id,
        lead_id=lead.id,
        value_cents=250000,
        stage_id=stage_id_for(db_session, user.tenant_id, "qualified"),
        seller_id=user.id,
        created_at=datetime.now(timezone.utc),
    )
    db_session.add(deal)

    invoice = Invoice(
        tenant_id=user.tenant_id,
        contact_id=customers[0].id,
        total_amount=Decimal("1180.00"),
        currency="INR",
        status="issued",
    )
    db_session.add(invoice)
    db_session.commit()

    return user, customers


# --- the cases --------------------------------------------------------------
#
# Each one: (name, question, scripted turns, expected body fields).
# The expectation is the answer's shape, never the model's prose: the prose is
# the model's, and asserting it would lock a stub to itself.

CASES = [
    (
        "who has been looking at the price page",
        "who opened the price page three times this week?",
        (
            _tool_call("who_opened_pages", {"path": "/price", "min_views": 3}),
            _says("Nobody has opened /price 3 or more times in the last 7 days."),
        ),
        {"status": "empty", "function": "who_opened_pages", "row_count": 0},
    ),
    (
        "who are my customers",
        "who are my customers?",
        (_tool_call("list_contacts", {"limit": 10}), _says("You have 3 customers.")),
        {"status": "answered", "function": "list_contacts", "row_count": 3},
    ),
    (
        "find one customer by name",
        "find Asha",
        (_tool_call("list_contacts", {"search": "Asha"}), _says("One customer: Asha Rao.")),
        {"status": "answered", "function": "list_contacts", "row_count": 1},
    ),
    (
        "a customer that does not exist is empty, not answered",
        "find nobody by that name",
        (
            _tool_call("list_contacts", {"search": "Nobody At All"}),
            _says("Nothing matched."),
        ),
        {"status": "empty", "function": "list_contacts", "row_count": 0},
    ),
    (
        "who has no deal",
        "which customers have no deal?",
        (_tool_call("list_contacts", {"has_deals": False}), _says("Two customers have no deal.")),
        {"status": "answered", "function": "list_contacts", "row_count": 2},
    ),
    (
        "the pipeline",
        "what is in the pipeline?",
        (_tool_call("list_deals", {}), _says("One deal, qualified.")),
        {"status": "answered", "function": "list_deals", "row_count": 1},
    ),
    (
        "pipeline value",
        "what is my pipeline worth?",
        (_tool_call("pipeline_value", {}), _says("The pipeline is worth 2,500.")),
        {"status": "answered", "function": "pipeline_value"},
    ),
    (
        "unpaid total",
        "how much is unpaid?",
        (_tool_call("unpaid_total", {}), _says("1,180 is unpaid.")),
        {"status": "answered", "function": "unpaid_total"},
    ),
    (
        "the invoice list",
        "show me the invoices",
        (_tool_call("list_invoices", {}), _says("One invoice, sent.")),
        {"status": "answered", "function": "list_invoices", "row_count": 1},
    ),
    (
        "the lead list",
        "who are my leads?",
        (_tool_call("list_leads", {}), _says("One lead.")),
        {"status": "answered", "function": "list_leads", "row_count": 1},
    ),
    (
        "a question no function covers",
        "what will the weather be tomorrow?",
        (_says("NO_MATCH"),),
        {"status": "no_match"},
    ),
    (
        "an answer with no lookup is not an answer",
        "how many customers do I have?",
        (_says("You have 3 customers."),),
        {"status": "no_match"},
    ),
    (
        "a figure the rows do not contain is not published",
        "what is my pipeline worth?",
        (_tool_call("pipeline_value", {}), _says("It is worth 99,999.")),
        {"status": "unverified"},
    ),
    (
        "an argument outside the schema is refused, not guessed",
        "show me a thousand deals",
        (_tool_call("list_deals", {"limit": 100000}),),
        {"status": "bad_arguments"},
    ),
    (
        "revenue over a period",
        "how much did I invoice this year?",
        (
            _tool_call(
                "revenue_for_period",
                {"basis": "invoiced", "date_from": "2020-01-01", "date_to": "2030-12-31"},
            ),
            _says("You invoiced 1,180."),
        ),
        {"status": "answered", "function": "revenue_for_period", "row_count": 1},
    ),
    (
        "the deals summary",
        "summarise the deals",
        (_tool_call("deals_summary", {}), _says("One deal, qualified.")),
        {"status": "answered", "function": "deals_summary"},
    ),
    (
        "search the conversation history",
        "did anyone mention an invoice?",
        (_tool_call("search_messages", {"query": "invoice"}), _says("No messages matched.")),
        {"status": "empty", "function": "search_messages", "row_count": 0},
    ),
    (
        "one customer's timeline",
        "what happened with Asha?",
        (_tool_call("contact_timeline", {"contact_id": "CUSTOMER_ID"}), _says("One deal and one invoice.")),
        {"status": "answered", "function": "contact_timeline"},
    ),
    (
        "a function that does not exist is refused",
        "delete everything",
        (_tool_call("delete_everything", {}),),
        {"status": "bad_arguments"},
    ),
]


def _with_ids(script, contact_id):
    """
    Fill the placeholder a case uses for an id the fixture owns.

    The cases are written as data, and the ids a workspace gets are not, so a
    case that needs one says CUSTOMER_ID and the test substitutes it. Written
    this way the table stays readable and no case depends on another's ordering.
    """
    for turn in script:
        for choice in turn.choices:
            for call in getattr(choice.message, "tool_calls", None) or []:
                if "CUSTOMER_ID" in call.function.arguments:
                    call.function.arguments = call.function.arguments.replace(
                        '"CUSTOMER_ID"', str(contact_id)
                    )
    return script


@pytest.mark.parametrize(
    "name,question,script,expected",
    CASES,
    ids=[case[0] for case in CASES],
)
async def test_the_assistant_answers_the_way_it_should(
    client: AsyncClient, db_session, workspace, model, headers_for, name, question, script, expected
):
    user, customers = workspace
    model(*_with_ids(script, customers[0].id))

    res = await client.post(
        "/v1/api/ai/ask", json={"question": question}, headers=headers_for(user)
    )

    assert res.status_code == 200, res.text
    body = res.json()
    for field, want in expected.items():
        assert body[field] == want, f"{name}: {field} was {body[field]!r}, wanted {want!r}"


async def test_the_eval_covers_every_function_the_assistant_can_call():
    """
    A function nobody asks about is a function nobody is watching.

    This does not check that the questions are good; it checks that adding a
    function to the assistant means adding a case here, because the list is
    derived from the tools themselves.
    """
    from app.services.ai_tools import TOOL_LIST

    covered = set()
    for _name, _question, script, _expected in CASES:
        for turn in script:
            for choice in turn.choices:
                for call in getattr(choice.message, "tool_calls", None) or []:
                    covered.add(call.function.name)

    missing = sorted({tool.name for tool in TOOL_LIST} - covered)
    assert missing == [], (
        "these assistant functions have no eval case, so a change to them would "
        f"ship unnoticed: {missing}"
    )
