# tests/integration/test_contacts.py
"""
Contacts through the API, as the product's role.

The suite runs the app on the owner connection, where row level security is
bypassed. This file shadows `client`, `db_session`, `test_user` and `auth_headers`
with app-role versions, so every test below runs under the policy without a line
of its body changing; seeding stays on the owner connection, because creating a
workspace is cross-tenant work by nature. The last test asks the database
directly, which is the part the API assertions cannot prove on their own.
"""
import pytest
from tests.conftest import confirmed
import uuid
from httpx import AsyncClient

# Mark all tests in this module as asyncio
pytestmark = pytest.mark.asyncio



# ---------------------------------------------------------------------------
# The app role, for this file only.
# ---------------------------------------------------------------------------


def _seeded_workspace(owner_session):
    from app.authentication.hashing import hash_password
    from app.core.roles import ROLE_ADMIN, seed_workspace_roles
    from app.models.auth import User
    from app.models.tenant import Tenant

    tenant = Tenant(name=f"Contacts {uuid.uuid4().hex[:6]}", currency="INR")
    owner_session.add(tenant)
    owner_session.commit()
    owner_session.refresh(tenant)
    roles = seed_workspace_roles(owner_session, tenant.id)
    user = User(
        email=f"contacts_{uuid.uuid4().hex[:8]}@example.com",
        hashed_password=hash_password("SecurePass123!"),
        name="Contacts Admin",
        tenant_id=tenant.id,
        role_id=roles[ROLE_ADMIN].id,
    )
    owner_session.add(user)
    owner_session.commit()
    owner_session.refresh(user)
    return tenant, user


@pytest.fixture
def workspace(app_role_client, mock_celery_tasks):
    client, owner_session = app_role_client
    tenant, user = _seeded_workspace(owner_session)
    return client, owner_session, tenant, user


@pytest.fixture
def client(workspace):
    return workspace[0]


@pytest.fixture
def db_session(workspace):
    return workspace[1]


@pytest.fixture
def test_user(workspace):
    return workspace[3]


@pytest.fixture
def auth_headers(workspace, headers_for):
    return headers_for(workspace[3])


# -----------------------------------------------------------------------------
# TESTS
# -----------------------------------------------------------------------------

async def test_create_contact_success(client: AsyncClient, auth_headers):
    """
    Happy Path: Create a standard contact.
    Uses global 'auth_headers' fixture for authentication.
    """
    payload = {
        "name": "Alice Wonderland",
        "email": f"alice_{uuid.uuid4().hex[:4]}@example.com",
        "phone": "+919876543210",
        "custom_fields": {"segment": "vip"}
    }
    
    # Path: /v1/api/contacts (Matches router.py structure)
    res = await client.post("/v1/api/contacts", json=payload, headers=auth_headers)
    
    # FIX: Router returns 201 Created
    assert res.status_code == 201, f"Failed: {res.text}"
    
    data = res.json()
    assert data["name"] == payload["name"]
    assert data["id"] is not None
    
    # Verify custom fields were saved and returned as dict
    assert data["custom_fields"] == {"segment": "vip"}

async def test_create_duplicate_phone_fails(client: AsyncClient, auth_headers):
    """
    Edge Case: The system must reject duplicate phone numbers.
    """
    # A unique number that is also a real shape: an Indian mobile is +91 and
    # ten digits starting 6-9. The old fixture cut a uuid to thirteen characters,
    # which produced numbers the validator now refuses - and which nothing could
    # have matched anyway.
    phone = f"+9198{uuid.uuid4().int % 10**8:08d}"
    
    payload_1 = {"name": "User One", "phone": phone}
    payload_2 = {"name": "User Two", "phone": phone}

    # First creation -> Success (201)
    res1 = await client.post("/v1/api/contacts", json=payload_1, headers=auth_headers)
    assert res1.status_code == 201

    # Second creation -> Should Fail (400 Bad Request)
    res2 = await client.post("/v1/api/contacts", json=payload_2, headers=auth_headers)
    assert res2.status_code == 400
    # The sentence names the record it collided with, because "already exists"
    # leaves the person holding a form with no way to find it.
    assert "already has User One" in res2.text
    assert phone in res2.text

async def test_get_contacts_pagination(client: AsyncClient, auth_headers):
    """
    Performance: Ensure listing contacts supports pagination.
    """
    # Create at least one contact to ensure list isn't empty
    await client.post("/v1/api/contacts", json={"name": "Pagination Test"}, headers=auth_headers)

    res = await client.get("/v1/api/contacts?skip=0&limit=5", headers=auth_headers)
    assert res.status_code == 200
    data = res.json()
    
    assert isinstance(data, list)
    assert len(data) <= 5

async def test_update_contact(client: AsyncClient, auth_headers):
    """
    CRUD: Verify update logic works.
    """
    # 1. Create
    phone = f"+9198{uuid.uuid4().int % 10**8:08d}"
    create_res = await client.post("/v1/api/contacts", json={"name": "Old Name", "phone": phone}, headers=auth_headers)
    contact_id = create_res.json()["id"]

    # 2. Update
    patch_payload = {"name": "New Name"}
    update_res = await client.put(f"/v1/api/contacts/{contact_id}", json=patch_payload, headers=auth_headers)
    
    assert update_res.status_code == 200
    assert update_res.json()["name"] == "New Name"
    # Ensure other fields remain unchanged
    assert update_res.json()["phone"] == phone

async def test_delete_contact(client: AsyncClient, auth_headers):
    """
    CRUD: Verify deletion.
    """
    # 1. Create
    phone = f"+9198{uuid.uuid4().int % 10**8:08d}"
    create_res = await client.post("/v1/api/contacts", json={"name": "To Delete", "phone": phone}, headers=auth_headers)
    contact_id = create_res.json()["id"]

    # 2. Delete
    del_res = await client.delete(f"/v1/api/contacts/{contact_id}", headers=confirmed(auth_headers))
    assert del_res.status_code == 200

    # 3. Verify it's gone
    get_res = await client.get(f"/v1/api/contacts/{contact_id}", headers=auth_headers)
    assert get_res.status_code == 404

# -----------------------------------------------------------------------------
# SORTING: the workspace's order, not the loaded page's
# -----------------------------------------------------------------------------

async def _seed_contacts(db_session, me, names):
    from app.models.crm import Contact

    for name in names:
        db_session.add(
            Contact(
                tenant_id=me.tenant_id,
                name=name,
                email=f"{name.lower().replace(' ', '.')}@sort.example",
                owner_id=me.id,
            )
        )
    db_session.commit()


async def test_sort_orders_the_workspace_not_the_page(
    client: AsyncClient, db_session, make_workspace_user, headers_for
):
    """
    Asking for the first five contacts by name must give the five first names
    in the workspace. Sorting the loaded page instead answered "the first five
    names, in order", which reads as the same list and is not.
    """
    me = make_workspace_user()
    # Created in an order that is deliberately not alphabetical, so a page
    # sort and a workspace sort give different answers.
    await _seed_contacts(
        db_session,
        me,
        ["Zoya Sorted", "Aaron Sorted", "Mira Sorted", "Bela Sorted", "Yusuf Sorted", "Cara Sorted"],
    )

    res = await client.get(
        "/v1/api/contacts?limit=3&sort=name&order=asc", headers=headers_for(me)
    )
    assert res.status_code == 200, res.text
    names = [row["name"] for row in res.json()]
    assert names == ["Aaron Sorted", "Bela Sorted", "Cara Sorted"], names

    res_desc = await client.get(
        "/v1/api/contacts?limit=3&sort=name&order=desc", headers=headers_for(me)
    )
    assert [row["name"] for row in res_desc.json()] == ["Zoya Sorted", "Yusuf Sorted", "Mira Sorted"]


async def test_an_unknown_sort_column_falls_back_instead_of_reaching_the_database(
    client: AsyncClient, db_session, make_workspace_user, headers_for
):
    """
    The sort parameter is an allowlist. A column name nobody vetted must not
    reach the query, and it must not turn into a 500 either.
    """
    me = make_workspace_user()
    await _seed_contacts(db_session, me, ["Delta Fallback", "Alpha Fallback"])

    for column in ["password_hash", "tenant_id; DROP TABLE contacts", "nope"]:
        res = await client.get(
            f"/v1/api/contacts?sort={column}&order=asc", headers=headers_for(me)
        )
        assert res.status_code == 200, f"{column}: {res.text}"
        assert len(res.json()) == 2


async def test_a_customer_with_invoices_is_deleted_and_the_invoice_stays(
    client: AsyncClient, auth_headers, db_session, test_user
):
    """
    Deleting a customer who has an invoice used to be refused, and the refusal
    told the person to void or reassign the invoices first. That is right for a
    business decision and wrong for a person asking to be forgotten: the invoice
    is a money record, so it stays and keeps the name it was issued under, and
    the customer goes. See test_a_customer_can_be_deleted_with_invoices.py for
    the snapshot, the dunning sweep and the export.
    """
    from decimal import Decimal

    from app.models.crm import Contact
    from app.models.finance import Invoice

    contact = Contact(
        tenant_id=test_user.tenant_id,
        name="Has Invoices",
        email=f"invoiced_{uuid.uuid4().hex[:6]}@example.com",
        owner_id=test_user.id,
    )
    db_session.add(contact)
    db_session.commit()
    db_session.refresh(contact)
    invoice = Invoice(
        tenant_id=test_user.tenant_id,
        contact_id=contact.id,
        total_amount=Decimal("250.00"),
        status="draft",
    )
    db_session.add(invoice)
    db_session.commit()
    invoice_id = invoice.id
    contact_id = contact.id

    res = await client.delete(f"/v1/api/contacts/{contact_id}", headers=confirmed(auth_headers))

    assert res.status_code in (200, 204), res.text
    db_session.expire_all()
    assert db_session.query(Contact).filter(Contact.id == contact_id).first() is None
    kept = db_session.query(Invoice).filter(Invoice.id == invoice_id).one()
    assert kept.contact_id is None
    assert kept.recipient_name == "Has Invoices"


async def test_a_contact_records_where_it_came_from(client: AsyncClient, auth_headers, db_session):
    from app.models.crm import Contact
    """
    Provenance: the audit asks for the source on every contact.

    The route decides it, not the body - a caller can say what it knows about
    the customer, not where the record came from.
    """
    res = await client.post(
        "/v1/api/contacts",
        json={
            "name": "Provenance Check",
            "email": f"prov_{uuid.uuid4().hex[:8]}@example.com",
            "source": "imported-from-somewhere",
        },
        headers=auth_headers,
    )

    assert res.status_code == 201, res.text
    assert res.json()["source"] == "manual"
    assert db_session.query(Contact).filter(Contact.id == res.json()["id"]).one().source == "manual"


async def test_a_new_contact_records_where_it_came_from(client: AsyncClient, db_session, auth_headers):
    """
    Provenance is the one field a contact can never be given later.

    Every contact in this build is typed in by a person, so every one of them
    should say so. The check that caught this looked for a creation path that
    wrote nothing at all: it was dead code, and it is gone.
    """
    from app.models.crm import Contact

    # A unique address: this row really commits now, so a fixed one collides
    # with the previous run's row and the query below matches more than one.
    email = f"provenance_{uuid.uuid4().hex[:8]}@example.com"

    res = await client.post(
        "/v1/api/contacts",
        json={"name": "Provenance Check", "email": email},
        headers=auth_headers,
    )
    assert res.status_code == 201, res.text

    row = db_session.query(Contact).filter(Contact.email == email).one()
    assert row.source == "manual", (
        f"a contact created through the form recorded source={row.source!r}; "
        "nothing can backfill this later"
    )


async def test_the_policy_hides_another_workspaces_contact(workspace):
    """The policy, not the contacts route's own scoping.

    Every test above proves the API is confined to the caller's workspace. This
    asks the database directly: an ordinary app-role session with a tenant set
    sees its own contacts and none of another workspace's. Pointed at the owner
    connection it fails, which is what makes it a policy check.
    """
    from sqlalchemy import text

    from tests.conftest import app_role_sessionmaker

    _, owner_session, mine, _ = workspace
    theirs, _ = _seeded_workspace(owner_session)

    owner_session.execute(
        text(
            "INSERT INTO contacts (tenant_id, name, email) VALUES "
            "(:mine, 'Mine', :mine_email), (:theirs, 'Theirs', :theirs_email)"
        ),
        {
            "mine": mine.id,
            "theirs": theirs.id,
            "mine_email": f"mine-{uuid.uuid4().hex[:8]}@example.com",
            "theirs_email": f"theirs-{uuid.uuid4().hex[:8]}@example.com",
        },
    )
    owner_session.commit()

    engine, Session = app_role_sessionmaker()
    try:
        with Session() as db:
            db.execute(
                text("SELECT set_config('app.current_tenant', :tenant, true)"),
                {"tenant": str(mine.id)},
            )
            seen = db.execute(
                text("SELECT count(*) FROM contacts WHERE tenant_id = :t"), {"t": mine.id}
            ).scalar()
            hidden = db.execute(
                text("SELECT count(*) FROM contacts WHERE tenant_id = :t"), {"t": theirs.id}
            ).scalar()
    finally:
        engine.dispose()

    assert seen >= 1, "the app role cannot see this workspace's own contacts"
    assert hidden == 0, (
        "the app role read another workspace's contacts with its own tenant set: "
        f"{hidden}. Row level security is not enforcing the policy."
    )
