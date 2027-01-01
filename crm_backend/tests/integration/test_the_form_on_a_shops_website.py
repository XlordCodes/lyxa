# tests/integration/test_the_form_on_a_shops_website.py
"""
The one endpoint anybody on the internet can write to.

Everything here is the abuse story, because that is what this route is: a form a
shop puts on its own website, filled in by strangers, writing into the shop's
workspace.

What has to hold, and is checked here rather than assumed:

- a workspace has no working form until it turns one on, and the form it has is
  created off;
- a submission to a form that is off, and a submission to a token that does not
  exist, get the same answer - otherwise a stranger can find out which tokens are
  real, and a real token is a real shop;
- a filled honeypot is answered like a good submission and stored nowhere;
- a good submission becomes a lead, on the workspace that owns the form, with
  where it came from recorded and the person's message on the lead's timeline;
- the ceilings are per network and per form, and either can refuse;
- rotating the token stops the old one.
"""

import uuid

import pytest
from httpx import AsyncClient

from app.models.crm import Lead
from app.models.lead_capture_form import LeadCaptureForm
from app.models.lead_provenance import LeadProvenance
from app.services import lead_capture, public_rate_limit

pytestmark = pytest.mark.asyncio


@pytest.fixture(autouse=True)
async def _a_fresh_hour():
    """
    The ceilings are hourly counters in Redis, so two tests in the same hour
    share one. Each test starts from an empty window rather than inheriting the
    last one's spending - which is what the first version of these tests did, and
    it made them fail in whatever order they happened to run.
    """
    from app.core.cache import invalidate_cache

    for scope in ("capture-ip", "capture-form"):
        try:
            await invalidate_cache(f"public:limit:{scope}:*")
        except Exception:  # noqa: BLE001 - no Redis in a unit run means no counters either
            pass
    yield


def _form(db, user, enabled: bool):
    form = lead_capture.ensure_form(db, user.tenant_id, user.id)
    form.enabled = enabled
    db.commit()
    db.refresh(form)
    return form


async def test_a_form_is_off_until_the_workspace_turns_it_on(
    client: AsyncClient, db_session, make_workspace_user, headers_for
):
    user = make_workspace_user()

    made = await client.get("/v1/api/capture/form", headers=headers_for(user))
    assert made.status_code == 200, made.text
    assert made.json()["enabled"] is False, "a new form must accept nothing"

    token = made.json()["token"]
    refused = await client.post(
        f"/v1/api/capture/{token}", json={"name": "A Stranger", "phone": "+919000000001"}
    )
    assert refused.status_code == 200 and refused.json() == {"ok": True}, refused.text

    on = await client.post("/v1/api/capture/form/enable", headers=headers_for(user))
    assert on.status_code == 200 and on.json()["enabled"] is True


async def test_an_unknown_token_and_an_off_form_answer_the_same_thing(
    client: AsyncClient, db_session, make_workspace_user, headers_for
):
    """One answer for both, or the endpoint enumerates workspaces."""
    user = make_workspace_user()
    form = _form(db_session, user, enabled=False)

    off = await client.post(
        f"/v1/api/capture/{form.token}", json={"name": "A Stranger", "phone": "+919000000002"}
    )
    unknown = await client.post(
        f"/v1/api/capture/{uuid.uuid4().hex}", json={"name": "A Stranger", "phone": "+919000000002"}
    )

    assert off.status_code == unknown.status_code == 200
    # Nothing a stranger could read a difference from: same status, same body.
    assert off.json() == unknown.json() == {"ok": True}, (
        "a stranger can tell a real token from a fake one by the answer"
    )


async def test_the_honeypot_is_answered_like_a_good_submission_and_stored_nowhere(
    client: AsyncClient, db_session, make_workspace_user, headers_for
):
    user = make_workspace_user()
    form = _form(db_session, user, enabled=True)
    tenant_id = user.tenant_id

    before = db_session.query(Lead).filter(Lead.tenant_id == tenant_id).count()
    res = await client.post(
        f"/v1/api/capture/{form.token}",
        json={
            "name": "A Robot",
            "phone": "+919000000003",
            "website": "http://spam.example",
        },
    )
    assert res.status_code == 200, res.text
    assert res.json() == {"ok": True}, "a caught bot must not be told it was caught"

    db_session.expire_all()
    after = db_session.query(Lead).filter(Lead.tenant_id == tenant_id).count()
    assert after == before, "a honeypot submission wrote a lead"


async def test_a_good_submission_becomes_a_lead_with_where_it_came_from(
    client: AsyncClient, db_session, make_workspace_user, headers_for
):
    user = make_workspace_user()
    form = _form(db_session, user, enabled=True)
    tenant_id = user.tenant_id

    res = await client.post(
        f"/v1/api/capture/{form.token}",
        json={
            "name": "Meera from the website",
            "phone": "09600000009",
            "email": "meera@example.com",
            "message": "Do you deliver to Salem?",
        },
    )
    assert res.status_code == 200, res.text
    assert res.json() == {"ok": True}

    db_session.expire_all()
    lead = (
        db_session.query(Lead)
        .filter(Lead.tenant_id == tenant_id, Lead.name == "Meera from the website")
        .one()
    )
    # The canonical number, so the same person typing it either way is one lead.
    assert lead.phone == "+919600000009"
    assert lead.email == "meera@example.com"

    provenance = (
        db_session.query(LeadProvenance)
        .filter(LeadProvenance.lead_id == lead.id)
        .one()
    )
    assert provenance.source == "web_form"
    assert provenance.source_file == f"form:{form.id}"

    from app.models.activity import Activity

    # The lead also carries the assignment line, so this asks for the note the
    # person wrote rather than for the only note on the lead.
    note = (
        db_session.query(Activity)
        .filter(
            Activity.lead_id == lead.id,
            Activity.channel == "note",
            Activity.body.contains("Salem"),
        )
        .one()
    )
    assert "Salem" in note.body


async def test_the_form_ceiling_refuses_and_the_lead_is_not_written(
    client: AsyncClient, db_session, make_workspace_user, headers_for, monkeypatch
):
    """Per form, per hour: the ceiling the workspace sets for its own form."""
    user = make_workspace_user()
    form = _form(db_session, user, enabled=True)
    tenant_id = user.tenant_id

    # One allowed submission, then the ceiling. The ceilings are the module's own
    # numbers now (network small, form large), so the test sets the network one
    # to 1 rather than hammering the real one.
    monkeypatch.setattr(lead_capture, "NETWORK_HOURLY", 1)

    first = await client.post(
        f"/v1/api/capture/{form.token}", json={"name": "First", "phone": "+919000000010"}
    )
    assert first.status_code == 200, first.text

    second = await client.post(
        f"/v1/api/capture/{form.token}", json={"name": "Second", "phone": "+919000000011"}
    )
    # Over the ceiling is answered like a lead that was written. A 429 only a
    # real token can produce is the enumeration oracle in a different coat.
    assert second.status_code == 200 and second.json() == {"ok": True}, second.text

    db_session.expire_all()
    names = [
        row.name
        for row in db_session.query(Lead).filter(Lead.tenant_id == tenant_id).all()
    ]
    assert "First" in names and "Second" not in names


async def test_rotating_the_token_stops_the_old_one(
    client: AsyncClient, db_session, make_workspace_user, headers_for
):
    user = make_workspace_user()
    form = _form(db_session, user, enabled=True)
    old = form.token

    rotated = await client.post("/v1/api/capture/form/rotate", headers=headers_for(user))
    assert rotated.status_code == 200, rotated.text
    new = rotated.json()["token"]
    assert new != old

    old_res = await client.post(
        f"/v1/api/capture/{old}", json={"name": "Old token", "phone": "+919000000012"}
    )
    assert old_res.status_code == 200 and old_res.json() == {"ok": True}, old_res.text

    new_res = await client.post(
        f"/v1/api/capture/{new}", json={"name": "New token", "phone": "+919000000013"}
    )
    assert new_res.status_code == 200, new_res.text


async def test_an_unknown_token_and_a_real_one_take_the_same_time(
    client: AsyncClient, db_session, make_workspace_user, headers_for
):
    """
    The clock must not be the oracle.

    The bodies are identical by design, but a write is more work than a 404, so
    without a floor on the answer time an attacker with a curl loop can tell a
    real token from a fake one by how long it took. Both paths are padded to the
    same minimum, so the two numbers have to be close.
    """
    import time as clock

    user = make_workspace_user()
    form = _form(db_session, user, enabled=True)

    started = clock.monotonic()
    await client.post(
        f"/v1/api/capture/{form.token}", json={"name": "Timed", "phone": "+919000000020"}
    )
    real = clock.monotonic() - started

    started = clock.monotonic()
    await client.post(
        f"/v1/api/capture/{uuid.uuid4().hex}", json={"name": "Timed", "phone": "+919000000021"}
    )
    fake = clock.monotonic() - started

    assert real >= lead_capture.MIN_ANSWER_SECONDS - 0.01
    assert fake >= lead_capture.MIN_ANSWER_SECONDS - 0.01
    # The floor follows the slowest write this process has seen, so on a loaded
    # machine both answers are padded to that write rather than to a constant.
    # The tolerance is the noise on top of that, not a licence for the gap the
    # hosted suite found (0.463s against 0.254s).
    assert abs(real - fake) < 0.1, (
        f"a real token took {real:.3f}s and a fake one {fake:.3f}s: the clock tells "
        "them apart"
    )


async def test_a_viewer_cannot_turn_the_form_on(
    client: AsyncClient, db_session, make_workspace_user, headers_for
):
    owner = make_workspace_user()
    lead_capture.ensure_form(db_session, owner.tenant_id, owner.id)
    viewer = make_workspace_user(tenant_id=owner.tenant_id, role="viewer")

    res = await client.post("/v1/api/capture/form/enable", headers=headers_for(viewer))
    assert res.status_code == 403, res.text


async def test_no_answer_tells_a_stranger_which_tokens_are_real(
    client: AsyncClient, db_session, make_workspace_user, headers_for, monkeypatch
):
    """
    The class this module exists for: one answer, for every outcome.

    A 404 for a token that does not exist and a 200 for one that does is a list
    of every shop using this product, one guess at a time. So is a 429 that only
    a real token can produce, and so is a 422 for a submission with no name in
    it. Every path below has to come back the same.
    """
    user = make_workspace_user()
    real = _form(db_session, user, enabled=True)
    off = _form(db_session, make_workspace_user(), enabled=False)

    answers = {}

    answers["unknown token"] = await client.post(
        f"/v1/api/capture/{uuid.uuid4().hex}", json={"name": "Someone"}
    )
    answers["form that is off"] = await client.post(
        f"/v1/api/capture/{off.token}", json={"name": "Someone"}
    )
    answers["honeypot filled"] = await client.post(
        f"/v1/api/capture/{real.token}", json={"name": "Someone", "website": "http://spam.example"}
    )
    answers["no name"] = await client.post(f"/v1/api/capture/{real.token}", json={"phone": "1"})
    answers["body over the cap"] = await client.post(
        f"/v1/api/capture/{real.token}", json={"name": "Someone", "message": "x" * 20000}
    )
    answers["a lead that was written"] = await client.post(
        f"/v1/api/capture/{real.token}", json={"name": "Meera", "phone": "+919000000030"}
    )

    # Then the ceiling, which used to be the loudest difference of all.
    monkeypatch.setattr(lead_capture, "NETWORK_HOURLY", 1)
    answers["over the ceiling"] = await client.post(
        f"/v1/api/capture/{real.token}", json={"name": "Once too often"}
    )

    for what, res in answers.items():
        assert res.status_code == 200, f"{what} answered {res.status_code}"
        assert res.json() == {"ok": True}, f"{what} answered {res.text}"


async def test_the_pasted_html_form_works_without_javascript(
    client: AsyncClient, db_session, make_workspace_user, headers_for
):
    """
    What a shop pastes into its own page is a plain form, and a browser posts
    that as a form - not as JSON. A route that only understood JSON would answer
    422 to every real enquiry from the snippet on the settings screen.
    """
    user = make_workspace_user()
    form = _form(db_session, user, enabled=True)

    res = await client.post(
        f"/v1/api/capture/{form.token}",
        data={"name": "Meera from a plain form", "phone": "09600000021", "message": "Do you deliver?"},
        headers={"content-type": "application/x-www-form-urlencoded"},
    )
    assert res.status_code == 200, res.text
    assert res.json() == {"ok": True}

    db_session.expire_all()
    names = [
        row.name
        for row in db_session.query(Lead).filter(Lead.tenant_id == user.tenant_id).all()
    ]
    assert "Meera from a plain form" in names, "a form post wrote no lead"


async def test_an_enquiry_a_ceiling_refused_is_counted_and_shown(
    client: AsyncClient, db_session, make_workspace_user, headers_for, monkeypatch
):
    """
    A ceiling must not lose an enquiry in silence.

    Twenty enquiries can arrive from one carrier address in an hour, so the
    network ceiling is a flood stop rather than a business limit - but when it
    does refuse a submission that looks like a person, the shop is told how many.
    A bot is not counted: the honeypot already knows it was not a person, and
    counting it would put a number on the screen that means nothing.

    The counter is recorded rather than read back, because the counter itself is
    Redis and every test in this file shares one hour and one client address, so
    the absolute number depends on what ran before it. What is being pinned here
    is the decision: a person's refused enquiry counts, a bot's does not.
    """
    user = make_workspace_user()
    form = _form(db_session, user, enabled=True)
    monkeypatch.setattr(lead_capture, "NETWORK_HOURLY", 1)

    counted: list[str] = []

    async def record(key: str, expire_seconds: int = 60):
        counted.append(key)
        return 1

    monkeypatch.setattr(lead_capture, "increment_counter", record)

    # The first one spends the ceiling, so the second is the one refused.
    allowed = await client.post(
        f"/v1/api/capture/{form.token}", json={"name": "First", "phone": "+919000000040"}
    )
    assert allowed.status_code == 200

    refused = await client.post(
        f"/v1/api/capture/{form.token}", json={"name": "Second", "phone": "+919000000041"}
    )
    assert refused.status_code == 200 and refused.json() == {"ok": True}
    assert len(counted) == 1 and "held" in counted[0], (
        "a real enquiry was refused by a ceiling and the shop will never hear about it"
    )

    bot = await client.post(
        f"/v1/api/capture/{form.token}",
        json={"name": "Third", "phone": "+919000000042", "website": "http://spam.example"},
    )
    assert bot.status_code == 200
    assert len(counted) == 1, "a bot was counted as an enquiry the shop lost"

    # And the number reaches the screen the shop looks at.
    shown = await client.get("/v1/api/capture/form", headers=headers_for(user))
    assert shown.status_code == 200, shown.text
    assert shown.json()["held_back_last_hour"] is not None
