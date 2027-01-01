# tests/integration/test_intake_doors.py
"""
Many intake doors, one ledger, and the first door kept.

The hosted form was one door. A shop that already has a website does not want to
replace its form, and a shop with a developer does not want to speak the hosted
form's shape. So there are two more ways in:

- the shop's own form, with its own field names, changing only the action URL;
- a JSON webhook, for a script or a tool that posts an object.

What has to hold for those doors to be worth having, and is checked here rather
than assumed:

- a shop's own field names land the same lead a hosted form would (your-name,
  mobile, e-mail, enquiry), because renaming its fields is the rebuild the door
  exists to avoid;
- the same person writing in through two doors is ONE lead, with the message
  from the second door on their timeline, not a second row a rep has to
  reconcile;
- the door they first came through is the one recorded, and a later door does
  not overwrite it - otherwise "first source" means "latest source";
- the webhook door answers a stranger exactly as the form door does, so it is
  not a way to find out which tokens are real.
"""

import uuid

import pytest
from httpx import AsyncClient

from app.models.activity import Activity
from app.models.crm import Lead
from app.models.lead_provenance import LeadProvenance
from app.services import lead_capture

pytestmark = pytest.mark.asyncio


@pytest.fixture(autouse=True)
async def _a_fresh_hour():
    """The ceilings are hourly counters in Redis; each test starts from empty."""
    from app.core.cache import invalidate_cache

    for scope in ("capture-ip", "capture-form"):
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


def _leads(db, tenant_id):
    return db.query(Lead).filter(Lead.tenant_id == tenant_id).all()


async def test_a_shops_own_field_names_land_the_same_lead(
    client: AsyncClient, db_session, make_workspace_user
):
    """
    The form the shop already has: your-name, mobile, e-mail, enquiry. It changes
    one line, the action URL, and the lead lands whole.
    """
    user = make_workspace_user()
    form = _form(db_session, user)

    res = await client.post(
        f"/v1/api/capture/{form.token}",
        data={
            "your-name": "Karthik Subramanian",
            "mobile": "+91 98765 43210",
            "e-mail": "karthik@example.com",
            "enquiry": "Do you have the 40-inch loom in stock?",
        },
    )
    assert res.status_code == 200, res.text
    assert res.json() == {"ok": True}

    leads = _leads(db_session, user.tenant_id)
    assert len(leads) == 1
    assert leads[0].name == "Karthik Subramanian"
    assert leads[0].phone and leads[0].phone.endswith("9876543210")
    assert leads[0].email == "karthik@example.com"

    notes = (
        db_session.query(Activity)
        .filter(Activity.tenant_id == user.tenant_id, Activity.lead_id == leads[0].id)
        .all()
    )
    # The lead now also carries a line saying who it was assigned to, which is
    # not part of what the person wrote; the enquiry notes are the rest.
    assert [n.body for n in notes if not n.body.startswith("Assigned to")] == [
        "Do you have the 40-inch loom in stock?"
    ]


async def test_the_webhook_door_takes_a_json_object_of_any_shape(
    client: AsyncClient, db_session, make_workspace_user
):
    """A script posting JSON, with its own names and a field nobody knows."""
    user = make_workspace_user()
    form = _form(db_session, user)

    res = await client.post(
        f"/v1/api/capture/hook/{form.token}",
        json={
            "Full Name": "Priya Nair",
            "contact_number": "9876543211",
            "mail": "priya@example.com",
            "requirement": "Quote for 200 metres",
            "utm_source": "instagram",
        },
    )
    assert res.status_code == 200, res.text
    assert res.json() == {"ok": True}

    leads = _leads(db_session, user.tenant_id)
    assert len(leads) == 1
    assert leads[0].name == "Priya Nair"
    assert leads[0].phone and leads[0].phone.endswith("9876543211")

    receipt = (
        db_session.query(LeadProvenance)
        .filter(LeadProvenance.tenant_id == user.tenant_id)
        .one()
    )
    assert receipt.source == "webhook", "the door a lead came through is recorded"


async def test_the_same_person_from_two_doors_is_one_lead_and_the_first_door_is_kept(
    client: AsyncClient, db_session, make_workspace_user
):
    """
    The point of the feature. One person, two doors, one row - and the door they
    first came through stays the answer to "where did this come from".
    """
    user = make_workspace_user()
    form = _form(db_session, user)

    first = await client.post(
        f"/v1/api/capture/{form.token}",
        data={"name": "Rahul Menon", "phone": "+91 98765 43212", "message": "First enquiry"},
    )
    assert first.status_code == 200, first.text

    second = await client.post(
        f"/v1/api/capture/hook/{form.token}",
        json={"name": "Rahul Menon", "phone": "9876543212", "notes": "Second enquiry"},
    )
    assert second.status_code == 200, second.text

    leads = _leads(db_session, user.tenant_id)
    assert len(leads) == 1, "one person is one lead, whatever door they came through"
    assert leads[0].name == "Rahul Menon"

    receipts = (
        db_session.query(LeadProvenance)
        .filter(LeadProvenance.tenant_id == user.tenant_id)
        .all()
    )
    assert len(receipts) == 1, "a second door is not a second origin"
    assert receipts[0].source == "web_form", "the first door is the one kept"

    notes = (
        db_session.query(Activity)
        .filter(Activity.tenant_id == user.tenant_id, Activity.lead_id == leads[0].id)
        .order_by(Activity.id.asc())
        .all()
    )
    assert [n.body for n in notes if not n.body.startswith("Assigned to")] == [
        "First enquiry",
        "Second enquiry",
    ], (
        "the second enquiry still lands on the person's timeline"
    )


async def test_an_unknown_token_answers_the_webhook_door_the_same_way(
    client: AsyncClient, db_session, make_workspace_user
):
    """No oracle on the new door either: a fake token is answered, not refused."""
    user = make_workspace_user()
    _form(db_session, user)

    res = await client.post(
        f"/v1/api/capture/hook/{uuid.uuid4().hex}",
        json={"name": "Nobody", "phone": "9876543213"},
    )
    assert res.status_code == 200, res.text
    assert res.json() == {"ok": True}
    assert _leads(db_session, user.tenant_id) == []


async def test_a_form_that_is_off_answers_the_webhook_door_the_same_way(
    client: AsyncClient, db_session, make_workspace_user
):
    user = make_workspace_user()
    form = _form(db_session, user, enabled=False)

    res = await client.post(
        f"/v1/api/capture/hook/{form.token}",
        json={"name": "Nobody", "phone": "9876543214"},
    )
    assert res.status_code == 200, res.text
    assert res.json() == {"ok": True}
    assert _leads(db_session, user.tenant_id) == []


async def test_a_lead_through_a_second_door_keeps_the_consent_basis_it_was_given(
    client: AsyncClient, db_session, make_workspace_user
):
    """
    The first receipt carries the basis somebody may be messaged on. A later
    enquiry must not quietly replace it with a fresh claim.
    """
    user = make_workspace_user()
    form = _form(db_session, user)

    await client.post(
        f"/v1/api/capture/{form.token}",
        data={"name": "Meera", "phone": "+91 98765 43215"},
    )
    await client.post(
        f"/v1/api/capture/hook/{form.token}",
        json={"name": "Meera", "phone": "9876543215"},
    )

    receipt = (
        db_session.query(LeadProvenance)
        .filter(LeadProvenance.tenant_id == user.tenant_id)
        .one()
    )
    assert receipt.consent_basis == "customer_provided"
