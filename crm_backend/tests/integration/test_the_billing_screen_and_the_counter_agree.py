# tests/integration/test_the_billing_screen_and_the_counter_agree.py
"""
The AI allowance the billing screen shows, and the number the routes enforce.

The failure this is written against is two numbers for one limit. The plan
catalogue advertised a daily AI ceiling per plan - 50 on Starter, 200 on Growth,
1,000 on Scale - and no route ever read it: ``app/services/ai_quota.py`` enforces
one deployment setting, ``AI_DAILY_REQUEST_QUOTA``, for every workspace. So a
workspace on Scale read "1,000 AI answers a day" on the billing screen and was
refused at 200, and a workspace on Starter read 50 while the counter would let it
run to 200. A screen that promises what the route refuses is worse than no
number at all.

The fix is one resolver: the screen reports ``ai_quota.daily_limit()``, the same
function the limiter calls, and no plan carries a ceiling of its own until plans
are real. These tests tie the two ends together rather than checking a constant.
"""

import pytest
from httpx import AsyncClient

from app.core.config import settings
from app.services import ai_quota
from app.services.ai_quota import AIQuotaExceeded

pytestmark = pytest.mark.asyncio


class FakeRedis:
    """Just the two commands the counter uses."""

    def __init__(self):
        self.store: dict[str, int] = {}

    def incr(self, key):
        self.store[key] = self.store.get(key, 0) + 1
        return self.store[key]

    def expire(self, key, seconds):
        return True


@pytest.fixture
def limit(monkeypatch):
    """Set the deployment's daily limit for one test, the way a deploy would."""

    def _set(value: int):
        monkeypatch.setattr(settings, "AI_DAILY_REQUEST_QUOTA", value)
        return value

    return _set


@pytest.fixture
def fake_redis(monkeypatch):
    client = FakeRedis()
    monkeypatch.setattr("app.core.cache._sync_client", client)
    return client


async def test_the_screen_reports_the_limit_the_counter_enforces(
    client: AsyncClient, make_workspace_user, headers_for, limit
):
    """A Starter workspace used to be told 50 while the counter allowed 200."""
    me = make_workspace_user()
    limit(7)

    body = (await client.get("/v1/api/billing", headers=headers_for(me))).json()

    assert body["ai_calls_per_day"] == 7, body


async def test_the_refusal_names_the_same_number_the_screen_shows(
    client: AsyncClient, make_workspace_user, headers_for, limit, fake_redis
):
    """The number a person is refused with is the number the screen gave them."""
    me = make_workspace_user()
    limit(3)

    for _ in range(3):
        ai_quota.consume(me.tenant_id)
    with pytest.raises(AIQuotaExceeded) as refusal:
        ai_quota.consume(me.tenant_id)

    body = (await client.get("/v1/api/billing", headers=headers_for(me))).json()

    assert refusal.value.limit == 3
    assert body["ai_calls_per_day"] == refusal.value.limit


async def test_no_plan_advertises_a_ceiling_of_its_own(
    client: AsyncClient, make_workspace_user, headers_for
):
    """
    Two numbers for one limit is the bug; a plan that carries one invites it back.

    The per-plan figures were a sketch of the pricing matrix, not something any
    route read. They are recorded in docs/BUILD-QUEUE.md, where a decision can
    pick them up, and they stay out of the payload until then.
    """
    me = make_workspace_user()

    body = (await client.get("/v1/api/billing", headers=headers_for(me))).json()

    assert "ai_calls_per_day" not in body["plan"]
    for entry in body["plans"]:
        assert "ai_calls_per_day" not in entry, entry
    # Scale used to promise "Higher AI ceiling", which no plan could deliver.
    scale = next(entry for entry in body["plans"] if entry["id"] == "scale")
    assert not any("ceiling" in feature.lower() for feature in scale["features"]), scale["features"]
