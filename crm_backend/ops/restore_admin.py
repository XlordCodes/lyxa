#!/usr/bin/env python
# crm_backend/ops/restore_admin.py
"""
Give a workspace its admin back, from the server, when it has none.

Why this exists: a workspace with no admin cannot be repaired from inside the
product. There is no admin session to call an endpoint with, no invite to send,
no role to change. The only way back is a change made on the server by somebody
with access to it, and that change should be a reviewed script rather than a
hand-written UPDATE.

It is deliberately narrow:

- it refuses when the workspace already has an admin, so it can never be used to
  hand out a second one;
- it refuses when the email and the workspace do not match exactly, and says
  which of the two was wrong;
- it does nothing without ``--yes``;
- it prints the workspace, the user and the role before and after, and the audit
  row it wrote;
- the audit row names this script as the actor. The trail should show a
  server-side change, not a person clicking something they did not click.

Usage, on the host that holds the database:

    python ops/restore_admin.py --workspace 12 --email owner@example.com --yes

Reads DATABASE_URL like the rest of the application.
"""

import argparse
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from app.core.roles import ROLE_ADMIN
from app.models.auth import Role, User
from app.models.tenant import Tenant
from app.services.audit_service import AuditService

#: What the audit row says the actor was. There is no user id: nobody clicked.
ACTOR = "ops/restore_admin.py"


def _fail(message: str) -> int:
    print(f"refused: {message}", file=sys.stderr)
    return 1


def restore(session, workspace_id: int, email: str, confirmed: bool) -> int:
    tenant = session.query(Tenant).filter(Tenant.id == workspace_id).one_or_none()
    if tenant is None:
        return _fail(f"there is no workspace with id {workspace_id}")

    user = (
        session.query(User)
        .filter(User.tenant_id == workspace_id, User.email == email)
        .one_or_none()
    )
    if user is None:
        return _fail(
            f"{email} is not a member of workspace {workspace_id} "
            f"({tenant.name}). Check the address, and check the workspace id."
        )

    admin_role = (
        session.query(Role)
        .filter(Role.tenant_id == workspace_id, Role.name == ROLE_ADMIN)
        .one_or_none()
    )
    if admin_role is None:
        return _fail(f"workspace {workspace_id} has no admin role to grant")

    existing = (
        session.query(User)
        .join(Role, Role.id == User.role_id)
        .filter(User.tenant_id == workspace_id, Role.name == ROLE_ADMIN)
        .count()
    )
    if existing:
        return _fail(
            f"workspace {workspace_id} already has {existing} admin(s), so this script "
            "has nothing to do. Promote someone from inside the product instead."
        )

    before = user.role.name if user.role else None
    print(f"workspace: {workspace_id} ({tenant.name})")
    print(f"user:      {user.email} (id {user.id})")
    print(f"role:      {before} -> {ROLE_ADMIN}")

    if not confirmed:
        print("nothing written. Re-run with --yes to make this change.")
        return 1

    user.role_id = admin_role.id
    # The session that had no admin rights must not keep running on the old
    # role: bump the version so every existing token is asked to sign in again.
    user.token_version = (user.token_version or 0) + 1
    AuditService(session).log_event(
        actor_id=None,
        entity="User",
        entity_id=user.id,
        action="update",
        changes={
            "role": {"old": before, "new": ROLE_ADMIN},
            "by": {"old": None, "new": ACTOR},
            "reason": {
                "old": None,
                "new": "the workspace had no admin and could not be repaired from inside it",
            },
        },
        tenant_id=workspace_id,
    )
    session.commit()

    print(f"done. {user.email} is now the admin of workspace {workspace_id}.")
    print(f"audit row written against User {user.id} with actor '{ACTOR}'.")
    return 0


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[1])
    parser.add_argument("--workspace", type=int, required=True, help="the workspace id")
    parser.add_argument("--email", required=True, help="the member to make admin")
    parser.add_argument(
        "--yes",
        action="store_true",
        help="actually write the change; without it the script only reports",
    )
    args = parser.parse_args(argv)

    url = os.environ.get("DATABASE_URL")
    if not url:
        return _fail("DATABASE_URL is not set")
    engine = create_engine(url)
    session = sessionmaker(bind=engine)()
    try:
        return restore(session, args.workspace, args.email, args.yes)
    finally:
        session.close()


if __name__ == "__main__":
    raise SystemExit(main())
