#!/usr/bin/env python3
"""
A workspace the harness can sign in to.

Run against the owner DSN, with the app-role DSN beside it: it creates the
workspace and its admin with the owner connection, then asserts the admin is
visible to the app role, because a harness account the application cannot see
would fail every check for the wrong reason.
"""

import os
import sys

import sqlalchemy as sa
from sqlalchemy.orm import sessionmaker

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))))

from app.authentication.hashing import hash_password  # noqa: E402
from app.core.roles import ROLE_ADMIN, seed_workspace_roles  # noqa: E402
from app.models.auth import User  # noqa: E402
from app.models.crm import Contact, Deal  # noqa: E402
from app.services import deal_stages  # noqa: E402
from app.models.tenant import Tenant  # noqa: E402


def main() -> int:
    owner_url = os.environ["DATABASE_URL"]
    app_url = os.environ["APP_DATABASE_URL"]
    email = os.environ.get("ADMIN_EMAIL", "admin@example.com")
    password = os.environ.get("ADMIN_PASSWORD", "harness_local_password_1")

    owner = sa.create_engine(owner_url, isolation_level="AUTOCOMMIT")
    Session = sessionmaker(bind=owner)
    session = Session()

    tenant = Tenant(name="Harness Workspace", currency="INR")
    session.add(tenant)
    session.commit()
    session.refresh(tenant)
    roles = seed_workspace_roles(session, tenant.id)

    existing = session.query(User).filter(User.email == email).first()
    if existing is None:
        user = User(
            email=email,
            hashed_password=hash_password(password),
            name="Harness Admin",
            tenant_id=tenant.id,
            role_id=roles[ROLE_ADMIN].id,
        )
        session.add(user)
        session.commit()
    print(f"workspace {tenant.id}, admin {email}")

    # Two contacts that are the same person written two ways, so the duplicates
    # page has a pair on it. Every screen check before this looked at an empty
    # state, which is the one state a list cannot get wrong: a pair is what shows
    # whether the reasons and the two sides actually render.
    admin = session.query(User).filter(User.email == email).first()
    pair = (
        ("Harness Duplicate", "+919876543210"),
        ("Harness Duplicate (old)", "098765 43210"),
    )
    for name, phone in pair:
        already = session.query(Contact).filter(Contact.name == name).first()
        if already is not None:
            continue
        session.add(
            Contact(tenant_id=tenant.id, name=name, phone=phone, owner_id=admin.id if admin else None)
        )
    session.commit()

    # Deals across three columns, so the board is looked at with cards on it
    # rather than in its empty state. A board with no deals is the one state it
    # cannot get wrong: what needs looking at is columns holding cards of
    # different widths at the narrowest screen.
    stages = deal_stages.seed_defaults(session, tenant.id)
    session.commit()
    # A deal has no name of its own: it is the customer's, so each one here gets
    # its own customer and the board prints that name on the card.
    board = (
        ("Harness Deal Meera", 12500000, 0),
        ("Harness Deal Salem", 480000, 1),
        ("Harness Deal Chennai", 9500000, 2),
    )
    for position, (name, value_cents, stage_index) in enumerate(board):
        customer = session.query(Contact).filter(Contact.name == name).first()
        if customer is None:
            customer = Contact(
                tenant_id=tenant.id,
                name=name,
                phone=f"+9190000000{position + 10:02d}",
                owner_id=admin.id if admin else None,
            )
            session.add(customer)
            session.commit()
            session.refresh(customer)
        if session.query(Deal).filter(Deal.contact_id == customer.id).first() is not None:
            continue
        session.add(
            Deal(
                tenant_id=tenant.id,
                value_cents=value_cents,
                stage_id=stages[stage_index].id,
                contact_id=customer.id,
                seller_id=admin.id if admin else None,
                probability=stages[stage_index].probability,
            )
        )
    session.commit()

    app = sa.create_engine(app_url)
    with app.connect() as connection:
        connection.execute(
            sa.text("SELECT set_config('app.current_tenant', :tid, false)"),
            {"tid": str(tenant.id)},
        )
        found = connection.execute(
            sa.text("SELECT count(*) FROM users WHERE email = :email"), {"email": email}
        ).scalar()
    if not found:
        print("the app role cannot see the harness admin", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
