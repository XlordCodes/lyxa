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
