# tests/integration/test_evidence_of_interest.py
"""
Evidence instead of scores.

The question a shop asks is "who has been looking at the price page", and the
answer this product gives is the pages and the count - never a score, a ranking
by intent, or a badge saying somebody is hot.

What has to hold:

- a page view is stored against the visitor the page names, and nothing else
  about the person is invented;
- an unnamed visit is not a person: it does not appear in an answer;
- when that browser identifies itself through the form, the views it already
  made become that person's - and views that already belong to somebody else
  are not moved;
- the beacon answers a stranger the same way the form door does, so it cannot
  be used to find out which tokens are real;
- one workspace never sees another's views.
"""

import uuid
from datetime import datetime, timedelta, timezone

import pytest
from httpx import AsyncClient

from app.models.crm import Lead
from app.models.page_view import PageView
from app.services import lead_capture, page_views

pytestmark = pytest.mark.asyncio


@pytest.fixture(autouse=True)
async def _a_fresh_hour():
    """The ceilings are hourly counters in Redis; each test starts from empty."""
    from app.core.cache import invalidate_cache

    for scope in ("view-ip", "view-form", "capture-ip", "capture-form"):
        try:
            await invalidate_cache(f"public:limit:{scope}:*")
        except Exception:  # noqa: BLE001 - no Redis in a unit run means no counters either
            pass
    yield


def _form(db, user, enabled: bool = True):
    form = lead_capture.ensure_form(db, user.tenant_id, user.id)
    form.enabled = enabled
    db.commit()
    db.refresh(form)
    return form


async def test_a_page_view_is_stored_against_the_visitor_the_page_names(
    client: AsyncClient, db_session, make_workspace_user
):
    user = make_workspace_user()
    form = _form(db_session, user)

    res = await client.post(
        f"/v1/api/capture/view/{form.token}",
        json={"visitor_id": "v-1", "path": "/price?utm_source=insta"},
    )
    assert res.status_code == 200, res.text
    assert res.json() == {"ok": True}

    rows = db_session.query(PageView).filter(PageView.tenant_id == user.tenant_id).all()
    assert len(rows) == 1
    assert rows[0].visitor_id == "v-1"
    assert rows[0].path == "/price", "the query string is not evidence, the path is"
    assert rows[0].lead_id is None, "a visit nobody has identified is not a person"


async def test_an_unnamed_visit_never_appears_in_an_answer(
    client: AsyncClient, db_session, make_workspace_user, headers_for
):
    user = make_workspace_user()
    form = _form(db_session, user)

    for _ in range(3):
        await client.post(
            f"/v1/api/capture/view/{form.token}",
            json={"visitor_id": "v-anon", "path": "/price"},
        )

    res = await client.get(
        "/v1/api/evidence/who-opened", params={"path": "/price", "min_views": 3}, headers=headers_for(user)
    )
    assert res.status_code == 200, res.text
    assert res.json() == [], "three views from nobody is not three views from somebody"


async def test_views_become_the_person_when_their_browser_identifies_itself(
    client: AsyncClient, db_session, make_workspace_user, headers_for
):
    """
    The stitch: this browser looked at the price page three times, then wrote in
    through the form. Now the question has an answer with a name on it.
    """
    user = make_workspace_user()
    form = _form(db_session, user)
    visitor = f"v-{uuid.uuid4().hex[:8]}"

    for _ in range(3):
        await client.post(
            f"/v1/api/capture/view/{form.token}",
            json={"visitor_id": visitor, "path": "/price"},
        )

    submitted = await client.post(
        f"/v1/api/capture/{form.token}",
        data={
            "name": "Karthik Subramanian",
            "phone": "+91 98765 43210",
            "visitor_id": visitor,
        },
    )
    assert submitted.status_code == 200, submitted.text

    res = await client.get(
        "/v1/api/evidence/who-opened", params={"path": "/price", "min_views": 3}, headers=headers_for(user)
    )
    assert res.status_code == 200, res.text
    body = res.json()
    assert len(body) == 1
    assert body[0]["name"] == "Karthik Subramanian"
    assert body[0]["views"] == 3
    assert body[0]["path"] == "/price"


async def test_a_visit_that_already_belongs_to_somebody_is_not_moved(
    client: AsyncClient, db_session, make_workspace_user
):
    """A shared browser must not hand one person's history to another."""
    user = make_workspace_user()
    form = _form(db_session, user)
    visitor = f"v-{uuid.uuid4().hex[:8]}"

    first = Lead(tenant_id=user.tenant_id, name="Priya Nair", status="new")
    db_session.add(first)
    db_session.commit()
    db_session.refresh(first)

    db_session.add(
        PageView(tenant_id=user.tenant_id, visitor_id=visitor, path="/price", lead_id=first.id)
    )
    db_session.commit()

    await client.post(
        f"/v1/api/capture/{form.token}",
        data={"name": "Rahul Menon", "phone": "+91 98765 43212", "visitor_id": visitor},
    )

    rows = db_session.query(PageView).filter(PageView.tenant_id == user.tenant_id).all()
    assert [r.lead_id for r in rows] == [first.id], "the earlier person keeps their own views"


async def test_the_beacon_answers_a_stranger_like_the_form_door(
    client: AsyncClient, db_session, make_workspace_user
):
    user = make_workspace_user()
    _form(db_session, user)

    res = await client.post(
        f"/v1/api/capture/view/{uuid.uuid4().hex}",
        json={"visitor_id": "v-x", "path": "/price"},
    )
    assert res.status_code == 200, res.text
    assert res.json() == {"ok": True}
    assert db_session.query(PageView).filter(PageView.tenant_id == user.tenant_id).count() == 0


async def test_the_answer_counts_views_in_the_window_and_names_the_pages(
    db_session, make_workspace_user
):
    user = make_workspace_user()
    lead = Lead(tenant_id=user.tenant_id, name="Meera", status="new")
    db_session.add(lead)
    db_session.commit()
    db_session.refresh(lead)

    now = datetime.now(timezone.utc)
    db_session.add_all(
        [
            PageView(tenant_id=user.tenant_id, visitor_id="v", path="/price", lead_id=lead.id,
                     occurred_at=now - timedelta(hours=1)),
            PageView(tenant_id=user.tenant_id, visitor_id="v", path="/price", lead_id=lead.id,
                     occurred_at=now - timedelta(hours=2)),
            PageView(tenant_id=user.tenant_id, visitor_id="v", path="/price", lead_id=lead.id,
                     occurred_at=now - timedelta(days=30)),
        ]
    )
    db_session.commit()

    week = page_views.who_opened(db_session, user.tenant_id, path="/price", min_views=2, days=7)
    assert len(week) == 1
    assert week[0]["views"] == 2, "a view from a month ago is not in this week"

    month = page_views.pages_for_lead(db_session, user.tenant_id, lead.id, days=30)
    assert [p["path"] for p in month] == ["/price", "/price"], "their pages inside the window, in order"

    wider = page_views.pages_for_lead(db_session, user.tenant_id, lead.id, days=60)
    assert [p["path"] for p in wider] == ["/price", "/price", "/price"], "a wider window holds the older one"


async def test_one_workspace_never_sees_another_workspaces_views(
    client: AsyncClient, db_session, make_workspace_user, headers_for
):
    mine = make_workspace_user()
    theirs = make_workspace_user()

    their_lead = Lead(tenant_id=theirs.tenant_id, name="Their Customer", status="new")
    db_session.add(their_lead)
    db_session.commit()
    db_session.refresh(their_lead)
    db_session.add(
        PageView(tenant_id=theirs.tenant_id, visitor_id="v", path="/price", lead_id=their_lead.id)
    )
    db_session.commit()

    res = await client.get(
        "/v1/api/evidence/who-opened", params={"path": "/price", "min_views": 1}, headers=headers_for(mine)
    )
    assert res.status_code == 200, res.text
    assert res.json() == []

    denied = await client.get(
        f"/v1/api/evidence/leads/{their_lead.id}/pages", headers=headers_for(mine)
    )
    assert denied.status_code == 404, "a stranger's lead reads as no such lead"


async def test_a_customer_who_comes_back_rings_a_bell_once_a_day(
    client: AsyncClient, db_session, make_workspace_user
):
    """
    The revisit alert. Somebody who was here before and comes back is worth
    telling; somebody reading a second page in the same visit is not, and a
    person who gets a bell for every page stops reading the bells.
    """
    from app.models.auth import Role
    from app.models.notification import Notification

    user = make_workspace_user()
    form = _form(db_session, user)
    visitor = f"v-{uuid.uuid4().hex[:8]}"

    lead = Lead(tenant_id=user.tenant_id, name="Karthik Subramanian", status="new", owner_id=user.id)
    db_session.add(lead)
    db_session.commit()
    db_session.refresh(lead)

    yesterday = datetime.now(timezone.utc) - timedelta(days=1)
    db_session.add(
        PageView(tenant_id=user.tenant_id, visitor_id=visitor, path="/price", lead_id=lead.id,
                 occurred_at=yesterday)
    )
    db_session.commit()

    res = await client.post(
        f"/v1/api/capture/view/{form.token}", json={"visitor_id": visitor, "path": "/price"}
    )
    assert res.status_code == 200, res.text

    bells = (
        db_session.query(Notification)
        .filter(Notification.tenant_id == user.tenant_id, Notification.kind == "page_revisit")
        .all()
    )
    assert len(bells) == 1, "a customer coming back is worth one bell"
    assert bells[0].user_id == user.id, "the person who owns the customer hears about it"
    assert "came back" in bells[0].title
    assert "/price" in (bells[0].body or "")
    assert "not what it means" in (bells[0].body or ""), "the bell reports the visit, not a verdict"

    # A second page in the same visit is not another bell.
    await client.post(
        f"/v1/api/capture/view/{form.token}", json={"visitor_id": visitor, "path": "/contact"}
    )
    bells = (
        db_session.query(Notification)
        .filter(Notification.tenant_id == user.tenant_id, Notification.kind == "page_revisit")
        .all()
    )
    assert len(bells) == 1, "one visit, one bell"


async def test_a_visit_from_somebody_who_was_never_identified_rings_nothing(
    client: AsyncClient, db_session, make_workspace_user
):
    """There is no person to tell anybody about, so nothing is written."""
    from app.models.notification import Notification

    user = make_workspace_user()
    form = _form(db_session, user)
    visitor = f"v-{uuid.uuid4().hex[:8]}"

    db_session.add(
        PageView(tenant_id=user.tenant_id, visitor_id=visitor, path="/price",
                 occurred_at=datetime.now(timezone.utc) - timedelta(days=2))
    )
    db_session.commit()

    await client.post(
        f"/v1/api/capture/view/{form.token}", json={"visitor_id": visitor, "path": "/price"}
    )
    assert (
        db_session.query(Notification)
        .filter(Notification.tenant_id == user.tenant_id, Notification.kind == "page_revisit")
        .count()
        == 0
    )


async def test_a_workspace_that_turns_the_bell_off_still_records_the_visit(
    client: AsyncClient, db_session, make_workspace_user, headers_for
):
    """
    The switch silences the bell, not the evidence. A shop that finds the alert
    noisy should still be able to ask who has been looking.
    """
    from app.models.notification import Notification
    from app.models.tenant import Tenant

    user = make_workspace_user()
    form = _form(db_session, user)
    visitor = f"v-{uuid.uuid4().hex[:8]}"

    lead = Lead(tenant_id=user.tenant_id, name="Meera", status="new", owner_id=user.id)
    db_session.add(lead)
    db_session.commit()
    db_session.refresh(lead)
    db_session.add(
        PageView(tenant_id=user.tenant_id, visitor_id=visitor, path="/price", lead_id=lead.id,
                 occurred_at=datetime.now(timezone.utc) - timedelta(days=1))
    )
    tenant = db_session.query(Tenant).filter(Tenant.id == user.tenant_id).one()
    tenant.page_revisit_alerts = False
    db_session.commit()

    await client.post(
        f"/v1/api/capture/view/{form.token}", json={"visitor_id": visitor, "path": "/price"}
    )

    assert (
        db_session.query(Notification)
        .filter(Notification.tenant_id == user.tenant_id, Notification.kind == "page_revisit")
        .count()
        == 0
    ), "the bell was turned off"

    rows = db_session.query(PageView).filter(PageView.tenant_id == user.tenant_id).all()
    assert len(rows) == 2, [ (r.path, r.occurred_at, r.lead_id) for r in rows ]

    found = await client.get(
        "/v1/api/evidence/who-opened", params={"path": "/price", "min_views": 2}, headers=headers_for(user)
    )
    assert found.status_code == 200, found.text
    assert found.json()[0]["views"] == 2, found.json()
