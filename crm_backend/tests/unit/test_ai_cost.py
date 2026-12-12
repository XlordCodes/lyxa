# tests/unit/test_ai_cost.py
"""
What a call cost, in whole paise.

The audit asks for AI spend capped in rupees per tenant. A cap needs a number,
and the number has to be an integer: a float total over a month of calls is a
cap that can be wrong by a paise and never quite trip.
"""

from types import SimpleNamespace

from app.core.config import settings
from app.services.ai_cost import cost_paise, spent_this_month, usage_from


def test_usage_is_read_from_the_response():
    response = SimpleNamespace(
        usage=SimpleNamespace(prompt_tokens=1200, completion_tokens=300)
    )
    assert usage_from(response) == (1200, 300)


def test_a_response_without_usage_counts_as_zero():
    assert usage_from(SimpleNamespace()) == (0, 0)


def test_cost_is_whole_paise_at_the_configured_price(monkeypatch):
    monkeypatch.setattr(settings, "AI_PRICE_PAISE_PER_1K_INPUT", 25)
    monkeypatch.setattr(settings, "AI_PRICE_PAISE_PER_1K_OUTPUT", 100)

    # 2000 input at 25p per 1k is 50p; 500 output at 100p per 1k is 50p.
    assert cost_paise(2000, 500) == 100
    assert isinstance(cost_paise(2000, 500), int)


def test_an_unpriced_model_costs_nothing(monkeypatch):
    monkeypatch.setattr(settings, "AI_PRICE_PAISE_PER_1K_INPUT", 0)
    monkeypatch.setattr(settings, "AI_PRICE_PAISE_PER_1K_OUTPUT", 0)
    assert cost_paise(1_000_000, 1_000_000) == 0


def test_a_month_of_calls_sums_to_an_integer(db_session, test_user):
    from app.models.ai_call import AiCall

    db_session.add(
        AiCall(
            tenant_id=test_user.tenant_id,
            outcome="answered",
            prompt_tokens=1000,
            completion_tokens=1000,
            cost_paise=7,
        )
    )
    db_session.add(
        AiCall(
            tenant_id=test_user.tenant_id,
            outcome="answered",
            prompt_tokens=1000,
            completion_tokens=1000,
            cost_paise=5,
        )
    )
    db_session.commit()

    assert spent_this_month(db_session, test_user.tenant_id) == 12
