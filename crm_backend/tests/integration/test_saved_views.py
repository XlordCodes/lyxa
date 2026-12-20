# tests/integration/test_saved_views.py
"""
Saved views: what a view may hold, and that it shows what it says it shows.

The point of these tests is that a saved view is not a second way of querying
the database. It is the list endpoint's own arguments, written down. So the test
that matters compares the two: the rows a saved view shows have to be the rows
the same filters give when they are passed to the list endpoint directly. If
those ever disagree, the view has become a promise the screen does not keep.
"""

import uuid

import pytest
from httpx import AsyncClient
from sqlalchemy import text

from app.services.saved_views import SavedViewError, clean_filters

pytestmark = pytest.mark.asyncio


def _unique(prefix: str) -> str:
    return f"{prefix} {uuid.uuid4().hex[:8]}"


async def test_a_view_saves_the_filters_and_gives_them_back(
    client: AsyncClient, db_session, make_workspace_user, headers_for
):
    user = make_workspace_user()
    name = _unique("Hot leads")

    made = await client.post(
        "/v1/api/saved-views",
        json={"entity": "leads", "name": name, "filters": {"statuses": ["new"], "q": "textile"}},
        headers=headers_for(user),
    )
    assert made.status_code == 201, made.text
    assert made.json()["filters"] == {"statuses": ["new"], "q": "textile"}

    listed = await client.get("/v1/api/saved-views?entity=leads", headers=headers_for(user))
    assert listed.status_code == 200, listed.text
    names = [row["name"] for row in listed.json()]
    assert name in names


async def test_a_view_shows_exactly_what_the_same_filters_show(
    client: AsyncClient, db_session, make_workspace_user, headers_for
):
    """
    The view is a promise about a list. This is the test that keeps it.

    Same workspace, same filters, two ways of asking: the ids have to match, or
    the screen is showing something the view does not say.
    """
    user = make_workspace_user()
    for name in ("Anita Textiles", "Bharath Steel", "Chitra Fabrics"):
        created = await client.post(
            "/v1/api/leads/",
            json={"name": name, "phone": f"+9190000{abs(hash(name)) % 100000:05d}"},
            headers=headers_for(user),
        )
        assert created.status_code in (200, 201), created.text

    filters = {"q": "Textiles"}
    direct = await client.get("/v1/api/leads/?q=Textiles", headers=headers_for(user))
    assert direct.status_code == 200, direct.text
    direct_ids = [row["id"] for row in direct.json()]
    assert direct_ids, "the fixture wrote no lead the filter matches"

    made = await client.post(
        "/v1/api/saved-views",
        json={"entity": "leads", "name": _unique("Textiles"), "filters": filters},
        headers=headers_for(user),
    )
    assert made.status_code == 201, made.text
    stored = made.json()["filters"]

    through_view = await client.get(
        "/v1/api/leads/?" + "&".join(f"{key}={value}" for key, value in stored.items()),
        headers=headers_for(user),
    )
    assert through_view.status_code == 200, through_view.text
    assert [row["id"] for row in through_view.json()] == direct_ids


@pytest.mark.parametrize(
    "entity,filters,why",
    [
        ("leads", {"stage": "won"}, "a filter the leads screen does not have"),
        ("leads", {"owner_id": "three"}, "an id that is not a number"),
        ("leads", {"created_after": "last tuesday"}, "a date that is not a date"),
        ("deals", {"statuses": ["new"]}, "a leads filter saved on the deals screen"),
        ("contacts", {"q": ["two", "values"]}, "text where a sentence belongs"),
        ("nonsense", {"q": "x"}, "a screen that does not exist"),
    ],
)
async def test_a_view_refuses_a_filter_the_screen_cannot_apply(
    client: AsyncClient, db_session, make_workspace_user, headers_for, entity, filters, why
):
    """
    A view that stored a filter the screen cannot apply would look saved and then
    show every row, which is worse than refusing to save it.
    """
    user = make_workspace_user()
    res = await client.post(
        "/v1/api/saved-views",
        json={"entity": entity, "name": _unique("Bad"), "filters": filters},
        headers=headers_for(user),
    )
    assert res.status_code == 400, f"{why}: {res.status_code} {res.text}"


async def test_two_views_cannot_share_a_name_on_one_screen(
    client: AsyncClient, db_session, make_workspace_user, headers_for
):
    user = make_workspace_user()
    name = _unique("Regulars")
    first = await client.post(
        "/v1/api/saved-views",
        json={"entity": "contacts", "name": name, "filters": {"q": "anita"}},
        headers=headers_for(user),
    )
    assert first.status_code == 201, first.text

    second = await client.post(
        "/v1/api/saved-views",
        json={"entity": "contacts", "name": name, "filters": {"q": "bharath"}},
        headers=headers_for(user),
    )
    assert second.status_code == 400, "a second view with the same name was allowed"

    # The same name on a different screen is a different view, and allowed.
    other = await client.post(
        "/v1/api/saved-views",
        json={"entity": "deals", "name": name, "filters": {"q": "anita"}},
        headers=headers_for(user),
    )
    assert other.status_code == 201, other.text


async def test_another_workspace_cannot_see_or_touch_a_view(
    client: AsyncClient, db_session, make_workspace_user, headers_for
):
    owner = make_workspace_user()
    stranger = make_workspace_user()

    made = await client.post(
        "/v1/api/saved-views",
        json={"entity": "leads", "name": _unique("Private"), "filters": {"q": "anita"}},
        headers=headers_for(owner),
    )
    assert made.status_code == 201, made.text
    view_id = made.json()["id"]

    listed = await client.get("/v1/api/saved-views", headers=headers_for(stranger))
    assert listed.status_code == 200
    assert all(row["id"] != view_id for row in listed.json())

    renamed = await client.patch(
        f"/v1/api/saved-views/{view_id}", json={"name": "Mine now"}, headers=headers_for(stranger)
    )
    assert renamed.status_code == 404, renamed.text

    deleted = await client.delete(f"/v1/api/saved-views/{view_id}", headers=headers_for(stranger))
    assert deleted.status_code == 404, deleted.text


async def test_a_viewer_can_read_views_but_not_change_them(
    client: AsyncClient, db_session, make_workspace_user, headers_for
):
    owner = make_workspace_user()
    viewer = make_workspace_user(tenant_id=owner.tenant_id, role="viewer")

    made = await client.post(
        "/v1/api/saved-views",
        json={"entity": "leads", "name": _unique("Shared"), "filters": {"q": "anita"}},
        headers=headers_for(owner),
    )
    assert made.status_code == 201, made.text

    listed = await client.get("/v1/api/saved-views", headers=headers_for(viewer))
    assert listed.status_code == 200, listed.text

    refused = await client.post(
        "/v1/api/saved-views",
        json={"entity": "leads", "name": _unique("Viewer"), "filters": {"q": "x"}},
        headers=headers_for(viewer),
    )
    assert refused.status_code == 403, refused.text


async def test_deleting_a_view_leaves_the_records_alone(
    client: AsyncClient, db_session, make_workspace_user, headers_for
):
    user = make_workspace_user()
    lead = await client.post(
        "/v1/api/leads/", json={"name": "Anita Textiles", "phone": "+919000000900"}, headers=headers_for(user)
    )
    assert lead.status_code in (200, 201), lead.text

    made = await client.post(
        "/v1/api/saved-views",
        json={"entity": "leads", "name": _unique("Anita"), "filters": {"q": "Anita"}},
        headers=headers_for(user),
    )
    view_id = made.json()["id"]

    gone = await client.delete(f"/v1/api/saved-views/{view_id}", headers=headers_for(user))
    assert gone.status_code == 204, gone.text

    still = await client.get("/v1/api/leads/?q=Anita", headers=headers_for(user))
    assert still.status_code == 200
    assert any(row["name"] == "Anita Textiles" for row in still.json())


async def test_the_vocabulary_only_names_arguments_the_list_endpoints_take():
    """
    Every key a view may store has to be a parameter the list endpoint on that
    screen actually accepts. This reads the routes rather than a list of names,
    so a rename on either side fails here instead of at the screen.
    """
    from tests.route_table import app_routes

    from app.services.saved_views import VOCABULARY

    paths = {
        "leads": "/v1/api/leads/",
        "deals": "/v1/api/deals/",
        "contacts": "/v1/api/contacts",
    }
    served = app_routes()
    for entity, path in paths.items():
        route = next(
            (r for served_path, r in served if served_path == path and "GET" in r.methods),
            None,
        )
        assert route is not None, f"no GET {path}"
        accepted = {param.name for param in route.dependant.query_params}
        unknown = set(VOCABULARY[entity]) - accepted
        assert not unknown, f"{entity} saves filters its list endpoint does not take: {unknown}"


async def test_an_empty_filter_is_not_a_filter():
    """Saving "nothing" would make a view look narrower than it is."""
    assert clean_filters("leads", {"q": "", "owner_id": None, "statuses": []}) == {}
    with pytest.raises(SavedViewError):
        clean_filters("leads", {"q": "x" * 500})
