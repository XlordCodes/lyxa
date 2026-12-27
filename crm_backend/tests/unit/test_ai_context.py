# tests/unit/test_ai_context.py
"""
What a follow-up is allowed to carry, and what it is not.

These are the decisions the conversation context makes, without a database and
without a model: which words count as a customer's name, whether the question
names a period, and what happens to an entity carried from an earlier turn when
the new question contradicts it.

The last group is the one that matters. A carried customer, period or stage is
an argument to the next question, so it has to fail closed: when the question
names something else, the old value is dropped and a call that submits it is
refused.
"""

import pytest

from app.services.ai_context import (
    BLOCK_CHARS,
    CarriedContact,
    Carried,
    CarriedContact,
    CarriedPeriod,
    ContextConflict,
    Turn,
    carried_from_turns,
    decide,
    mentions_period,
    mentions_stages,
    name_tokens,
    render_block,
)

PRIYA = CarriedContact(id=2, name="Priya Sharma")
OCTOBER = CarriedPeriod(
    start_field="date_from", start="2026-10-01", end_field="date_to", end="2026-10-31"
)


def _view(question, *, carried=None, named=(), turns=()):
    return decide(
        question,
        conversation_id="conv-12345678",
        turns=list(turns),
        carried=carried or Carried(),
        named_contacts=list(named),
    )


# --- what counts as a name -------------------------------------------------

def test_the_capitalised_words_of_a_question_are_its_candidates():
    # "What" is a candidate now too. It matches no contact, so it costs one
    # lookup and changes nothing.
    assert name_tokens("What about Priya Sharma?") == ["what", "priya", "sharma"]


def test_every_capitalised_word_is_a_candidate():
    """
    There is no English stoplist any more, on the user's instruction: "you cant
    expect the user to type the name with initials anyways. the ai cant break
    the query down?" A question word is a candidate, costs one indexed lookup,
    matches nothing, and the carried customer survives it.
    """
    assert name_tokens("Which of those is biggest?") == ["which"]
    assert name_tokens("Show me the unpaid invoices for the Lyxa team") == ["show", "lyxa"]


def test_a_company_name_with_an_ampersand_yields_its_words():
    # The ampersand is not part of a word; the two words either side are, which
    # is what the contact lookup needs to find "Sharma & Sons".
    assert name_tokens("how is Sharma & Sons doing?") == ["sharma", "sons"]


# --- periods and stages ----------------------------------------------------

@pytest.mark.parametrize(
    "question",
    [
        "and last month?",
        "what about this quarter",
        "revenue in October",
        "what did we do in 2026",
        "and since 2026-09-01",
        "how about today",
        "Q3 numbers",
    ],
)
def test_a_question_that_names_a_period_is_recognised(question):
    assert mentions_period(question) is True


@pytest.mark.parametrize(
    "question",
    ["which of those is biggest?", "what did we discuss with them?", "and the pipeline?"],
)
def test_a_question_that_names_no_period_is_recognised(question):
    assert mentions_period(question) is False


def test_stages_named_in_the_question_are_found_in_order():
    assert mentions_stages("which deals are won and which are lost?") == ("won", "lost")
    assert mentions_stages("what is in negotiation") == ("negotiation",)
    assert mentions_stages("show me everything") == ()


# --- carrying a customer ---------------------------------------------------

def test_a_question_that_names_nobody_keeps_the_customer():
    view = _view("which of those is biggest?", carried=Carried(contact=PRIYA))

    assert view.kept.contact == PRIYA
    assert view.carried_labels == ["customer: Priya Sharma (contact_id 2)"]
    assert view.forbidden_contact_ids == ()
    view.guard("contact_timeline", {"contact_id": 2})  # no refusal


def test_a_question_that_names_the_same_customer_keeps_it():
    view = _view("and what about Priya?", carried=Carried(contact=PRIYA), named=[(2, "Priya Sharma")])

    assert view.kept.contact == PRIYA
    view.guard("contact_timeline", {"contact_id": 2})


def test_a_question_that_names_another_customer_drops_the_earlier_one():
    view = _view(
        "what did we discuss with Anand Textiles?",
        carried=Carried(contact=PRIYA),
        named=[(3, "Anand Textiles")],
    )

    assert view.kept.contact is None
    assert view.carried_labels == []
    assert view.forbidden_contact_ids == (2,)
    assert "Anand Textiles" in view.dropped_labels[0]

    with pytest.raises(ContextConflict):
        view.guard("contact_timeline", {"contact_id": 2})


def test_a_name_this_workspace_does_not_have_keeps_the_carried_customer():
    """
    Overruled by the user, correctly. A capitalised word is not evidence of a
    person, and a name no record answers to does not make the earlier customer
    the wrong one. It is reported instead, so the model asks who is meant.
    """
    view = _view("what about Ravi?", carried=Carried(contact=PRIYA))

    assert view.kept.contact is not None
    assert view.kept.contact.id == PRIYA.id
    assert view.forbidden_contact_ids == ()
    assert "ravi" in view.unresolved_names
    view.guard("contact_timeline", {"contact_id": 2})


def test_a_word_that_resolves_to_a_contact_is_not_reported_as_unresolved():
    view = _view("and Priya?", carried=Carried(contact=PRIYA), named=[(2, "Priya Sharma")])

    assert view.kept.contact is not None
    assert "priya" not in view.unresolved_names
    assert "sharma" not in view.unresolved_names


def test_a_customer_carried_from_a_turn_that_named_no_one_is_never_invented():
    view = _view("and last month?", carried=Carried(period=OCTOBER))
    assert view.kept.contact is None
    assert view.forbidden_contact_ids == ()


# --- carrying a period -----------------------------------------------------

def test_a_question_that_names_a_period_drops_the_earlier_one():
    view = _view("and last month?", carried=Carried(contact=PRIYA, period=OCTOBER))

    assert view.kept.period is None
    assert view.kept.contact == PRIYA  # the customer is still the same one
    assert view.forbidden_period == OCTOBER

    with pytest.raises(ContextConflict):
        view.guard("revenue_for_period", {"basis": "won", "date_from": "2026-10-01", "date_to": "2026-10-31"})

    # A period the model worked out itself is what the question asked for.
    view.guard("revenue_for_period", {"basis": "won", "date_from": "2026-09-01", "date_to": "2026-09-30"})


def test_a_question_that_names_no_period_keeps_the_earlier_one():
    view = _view("which of those is biggest?", carried=Carried(period=OCTOBER))

    assert view.kept.period == OCTOBER
    assert view.forbidden_period is None
    view.guard("revenue_for_period", {"basis": "won", "date_from": "2026-10-01", "date_to": "2026-10-31"})


# --- carrying a stage ------------------------------------------------------

def test_a_question_that_names_another_stage_drops_the_earlier_one():
    view = _view("and the lost ones?", carried=Carried(stages=("won",)))

    assert view.kept.stages == ()
    assert view.forbidden_stages == ("won",)
    with pytest.raises(ContextConflict):
        view.guard("list_deals", {"stage": ["won"]})
    view.guard("list_deals", {"stage": ["lost"]})


def test_a_question_that_names_the_same_stage_keeps_it():
    view = _view("and how many were won?", carried=Carried(stages=("won",)))

    assert view.kept.stages == ("won",)
    view.guard("list_deals", {"stage": ["won"]})


# --- what the model is told ------------------------------------------------

def _turn(question, function_name="list_deals", arguments=None, rows=1):
    return Turn(
        question=question,
        function_name=function_name,
        arguments=arguments if arguments is not None else {},
        outcome="answered",
        row_count=rows,
        created_at=None,
    )


def test_the_block_holds_the_earlier_questions_and_the_resolved_entities():
    view = _view(
        "and last month?",
        carried=Carried(contact=PRIYA, period=OCTOBER),
        turns=[
            _turn(
                "how much did we win in October?",
                "revenue_for_period",
                {"basis": "won", "date_from": "2026-10-01", "date_to": "2026-10-31"},
            )
        ],
    )

    assert "Earlier in this conversation" in view.block
    assert "how much did we win in October?" in view.block
    assert "revenue_for_period(basis=won, date_from=2026-10-01, date_to=2026-10-31)" in view.block
    assert "contact_id 2" in view.block
    assert "ignore the ones above" in view.block


def test_the_block_never_grows_past_its_limit():
    turns = [_turn("question number %d " % index + "x" * 400) for index in range(40)]
    view = _view("and last month?", carried=Carried(contact=PRIYA), turns=turns)

    assert len(view.block) <= BLOCK_CHARS
    assert "question number 39" in view.block  # the newest turn is the one kept


def test_nothing_to_carry_means_no_block_at_all():
    view = _view("what deals do we have?")
    assert view.block == ""
    assert view.carried_labels == []


# --- reading the turns back ------------------------------------------------

def test_the_newest_turn_decides_the_customer():
    turns = [
        _turn("what did we discuss with Priya?", "contact_timeline", {"contact_id": 2}),
        _turn("and Anand?", "contact_timeline", {"contact_id": 3}),
    ]
    carried = carried_from_turns(turns)
    assert carried.contact.id == 3


def test_the_period_comes_from_the_function_that_takes_one():
    turns = [
        _turn(
            "revenue in October",
            "revenue_for_period",
            {"basis": "won", "date_from": "2026-10-01", "date_to": "2026-10-31"},
        )
    ]
    carried = carried_from_turns(turns)
    assert carried.period.label() == "2026-10-01 to 2026-10-31"


def test_a_period_that_is_not_a_date_carries_nothing():
    turns = [_turn("revenue", "revenue_for_period", {"date_from": "last month", "date_to": "2026-10-31"})]
    carried = carried_from_turns(turns)
    assert carried.period.end == "2026-10-31"
    assert carried.period.start is None


def test_a_stage_a_tool_call_named_is_carried_as_it_was_written():
    """
    What a tool call asked for is carried, not filtered against a fixed list.

    The stages are rows in the workspace now, so "is this a stage" is a question
    only the database can answer: `resolve` drops the ones this workspace does not
    have, and says so. This function used to drop them against a tuple in the
    schema, which is the spelling the rows replaced.
    """
    turns = [_turn("deals", "list_deals", {"stage": ["won", "invented"]})]
    assert carried_from_turns(turns).stages == ("won", "invented")


# --- the page the question came from ---------------------------------------

def test_a_page_customer_is_carried_into_the_question():
    view = decide(
        "what did they say about pricing?",
        conversation_id=None,
        turns=[],
        carried=Carried(),
        named_contacts=[],
        page_contact=PRIYA,
        page_label="contact 2",
    )

    assert view.kept.contact == PRIYA
    assert view.carried_labels == ["on this page: Priya Sharma (contact_id 2)"]
    assert view.page_note == "The user is on contact 2."
    assert "contact_id 2" in view.block
    view.guard("contact_timeline", {"contact_id": 2})


def test_the_page_beats_a_customer_carried_from_an_earlier_turn():
    view = decide(
        "and the invoices?",
        conversation_id="conv-1",
        turns=[],
        carried=Carried(contact=CarriedContact(id=9, name="Earlier Person")),
        named_contacts=[],
        page_contact=PRIYA,
        page_label="contact 2",
    )

    assert view.kept.contact == PRIYA
    assert any("page is a different one" in reason for reason in view.dropped_labels)
    with pytest.raises(ContextConflict):
        view.guard("contact_timeline", {"contact_id": 9})


def test_a_question_that_names_another_customer_drops_the_page_customer():
    view = decide(
        "what about Anand Textiles?",
        conversation_id=None,
        turns=[],
        carried=Carried(),
        named_contacts=[(3, "Anand Textiles")],
        page_contact=PRIYA,
        page_label="contact 2",
    )

    assert view.kept.contact is None
    assert view.forbidden_contact_ids == (2,)
    with pytest.raises(ContextConflict):
        view.guard("contact_timeline", {"contact_id": 2})
