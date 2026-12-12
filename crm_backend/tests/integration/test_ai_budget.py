# tests/integration/test_ai_budget.py
"""
Module: AI Budget Tests
Context: Pod C - AI Access

The monthly ceiling is the only thing standing between one workspace and the
platform's model key for a whole month. These tests check that it is checked
before the call rather than after, that it is arithmetic on integers, and that
a workspace that has spent its budget is told what it spent.

The price and the ceiling are configuration, so every test sets them; a
deployment that sets neither is unpriced and uncapped, which is what the
defaults say.
"""

import pytest

from app.models.ai_call import AiCall
from app.services import ai_cost
from app.services.ai_cost import AIBudgetExceeded, enforce_budget, rupees, spent_this_month

pytestmark = pytest.mark.asyncio


@pytest.fixture
def prices(monkeypatch):
    """One rupee per thousand prompt tokens, two per thousand completion."""

    def _set(prompt: int = 100, completion: int = 200):
        from app.core.config import settings

        monkeypatch.setattr(settings, "AI_PRICE_PAISE_PER_1K_INPUT", prompt)
        monkeypatch.setattr(settings, "AI_PRICE_PAISE_PER_1K_OUTPUT", completion)

    _set()
    return _set


@pytest.fixture
def ceiling(monkeypatch):
    def _set(paise: int):
        from app.core.config import settings

        monkeypatch.setattr(settings, "AI_MONTHLY_BUDGET_PAISE", paise)

    return _set


def _spend(db, tenant_id, cost_paise, user_id=None):
    db.add(
        AiCall(
            tenant_id=tenant_id,
            user_id=user_id,
            question="how many deals did we win",
            outcome="answered",
            cost_paise=cost_paise,
        )
    )
    db.commit()


async def test_the_total_is_the_sum_of_what_each_call_cost(
    db_session, make_workspace_user, prices, ceiling
):
    me = make_workspace_user()
    _spend(db_session, me.tenant_id, 1234)
    _spend(db_session, me.tenant_id, 766)

    assert spent_this_month(db_session, me.tenant_id) == 2000


async def test_a_call_that_recorded_no_cost_adds_nothing(
    db_session, make_workspace_user, prices, ceiling
):
    me = make_workspace_user()
    db_session.add(
        AiCall(
            tenant_id=me.tenant_id,
            user_id=me.id,
            question="provider failed",
            outcome="error",
            cost_paise=None,
        )
    )
    db_session.commit()

    assert spent_this_month(db_session, me.tenant_id) == 0


async def test_another_workspaces_spend_does_not_count(
    db_session, make_workspace_user, prices, ceiling
):
    mine = make_workspace_user()
    theirs = make_workspace_user()
    _spend(db_session, theirs.tenant_id, 50_000)

    assert spent_this_month(db_session, mine.tenant_id) == 0


async def test_a_workspace_at_its_ceiling_is_refused(
    db_session, make_workspace_user, prices, ceiling
):
    ceiling(10_000)
    me = make_workspace_user()
    _spend(db_session, me.tenant_id, 9_000)
    enforce_budget(db_session, me.tenant_id)  # still under: allowed

    _spend(db_session, me.tenant_id, 1_000)
    with pytest.raises(AIBudgetExceeded) as caught:
        enforce_budget(db_session, me.tenant_id)

    error = caught.value
    assert error.spent_paise == 10_000
    assert error.limit_paise == 10_000
    assert "100.00" in str(error)
    assert "starts again on" in str(error)


async def test_a_ceiling_of_zero_means_no_ceiling(
    db_session, make_workspace_user, prices, ceiling
):
    ceiling(0)
    me = make_workspace_user()
    _spend(db_session, me.tenant_id, 10_000_000)

    enforce_budget(db_session, me.tenant_id)  # does not raise


async def test_the_refusal_comes_before_the_provider_is_called(
    db_session, make_workspace_user, prices, ceiling, monkeypatch
):
    """
    A call over the ceiling must not reach the model.

    The fake client raises if it is built at all, so a check that happens after
    the provider call - or not at all - fails here rather than showing up as a
    workspace that quietly spent past its budget.
    """
    from app.core.config import settings
    from app.services import ai_query_service

    ceiling(1_000)
    me = make_workspace_user()
    _spend(db_session, me.tenant_id, 1_000)

    def _never(**kwargs):
        raise AssertionError("the provider was built for a call over the ceiling")

    monkeypatch.setattr(settings, "OPENAI_API_KEY", "sk-test-dummy-key")
    monkeypatch.setattr(ai_query_service, "build_client", _never)

    with pytest.raises(AIBudgetExceeded):
        ai_query_service.ask(
            db_session,
            tenant_id=me.tenant_id,
            user_id=me.id,
            question="how many deals did we win this month",
        )

    # No row was written for a question that was never asked.
    rows = (
        db_session.query(AiCall)
        .filter(
            AiCall.tenant_id == me.tenant_id,
            AiCall.question == "how many deals did we win this month",
        )
        .count()
    )
    assert rows == 0


async def test_the_route_says_what_was_spent(
    client, db_session, make_workspace_user, headers_for, prices, ceiling, monkeypatch
):
    from app.core.config import settings

    ceiling(50_000)
    me = make_workspace_user()
    _spend(db_session, me.tenant_id, 50_000)
    monkeypatch.setattr(settings, "OPENAI_API_KEY", "sk-test-dummy-key")

    res = await client.post(
        "/v1/api/ai/ask",
        headers=headers_for(me),
        json={"question": "how many deals did we win this month"},
    )

    assert res.status_code == 429, res.text
    detail = res.json()["detail"]
    assert "500.00" in detail, detail
    assert "starts again on" in detail, detail


async def test_rupees_are_grouped_the_way_they_are_written():
    assert rupees(0) == "0.00"
    assert rupees(5) == "0.05"
    assert rupees(12_345) == "123.45"
    assert rupees(1_23_45_678) == "1,23,456.78"
    assert rupees(10_00_00_000) == "10,00,000.00"


async def test_cost_is_whole_paise_rounded_once(monkeypatch):
    from app.core.config import settings

    monkeypatch.setattr(settings, "AI_PRICE_PAISE_PER_1K_INPUT", 100)
    monkeypatch.setattr(settings, "AI_PRICE_PAISE_PER_1K_OUTPUT", 200)

    # 1,000 prompt + 500 completion = 100 + 100 = 200 paise.
    assert ai_cost.cost_paise(1_000, 500) == 200
    # 1 prompt token at a paise per thousand rounds to nothing, not to a paisa.
    assert ai_cost.cost_paise(1, 0) == 0
    assert isinstance(ai_cost.cost_paise(1_000, 500), int)
