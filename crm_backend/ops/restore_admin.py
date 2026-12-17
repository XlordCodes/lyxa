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

    OPS_DATABASE_URL=postgresql://... python ops/restore_admin.py \
        --workspace 12 --email owner@example.com --yes

The connection must be able to read across workspaces. tenants, users, roles and
audit_logs are row-level secured and forced, so a plain application connection
sees no rows at all and this script would report a workspace that exists as
missing - which is what it used to do. The app's own cross-tenant session is used
by default (the same one the background workers use), and ``--database-url`` or
``OPS_DATABASE_URL`` overrides it when the operator has a different credential.
"""

import argparse
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from sqlalchemy import create_engine, text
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


def _session(url: str | None):
    """
    A session that may read across workspaces.

    With no URL, this is the application's own cross-tenant session - the one the
    Celery workers and the seeders use - so the app's configured credentials are
    enough. With a URL, the same thing is built by hand: the marker in
    ``session.info`` is what makes the connection write
    ``app.current_tenant = 'bypass'`` on the first statement of every
    transaction, which is the only way past FORCE row level security.
    """
    if not url:
        from app.database import worker_session

        return worker_session(), True

    from app.database import CROSS_TENANT_SESSION

    engine = create_engine(url)
    session = sessionmaker(bind=engine)()
    session.info[CROSS_TENANT_SESSION] = True
    return session, True


def _can_see_across_workspaces(session) -> bool:
    """Whether this connection can read the tenants table at all."""
    try:
        return session.execute(text("SELECT count(*) FROM tenants")).scalar() > 0
    except Exception:
        return False


def restore(session, workspace_id: int, email: str, confirmed: bool) -> int:
    tenant = session.query(Tenant).filter(Tenant.id == workspace_id).one_or_none()
    if tenant is None:
        if not _can_see_across_workspaces(session):
            # The sentence this replaces said "there is no workspace with id N",
            # which sent the operator looking for a missing workspace when the
            # real problem was the connection.
            return _fail(
                f"this connection can see no workspaces at all, so it cannot tell whether "
                f"{workspace_id} exists. tenants is row-level secured: a plain application "
                "connection sees nothing. Pass a connection that can read across workspaces "
                "with --database-url or OPS_DATABASE_URL, or run with the application's own "
                "cross-tenant session."
            )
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
        "--database-url",
        default=None,
        help="a connection that can read across workspaces; OPS_DATABASE_URL is used "
        "when this is not given, and the application's own cross-tenant session "
        "when neither is set",
    )
    parser.add_argument(
        "--yes",
        action="store_true",
        help="actually write the change; without it the script only reports",
    )
    args = parser.parse_args(argv)

    url = args.database_url or os.environ.get("OPS_DATABASE_URL") or None
    try:
        session, _ = _session(url)
    except Exception as exc:
        return _fail(f"could not open a database session: {exc}")
    try:
        return restore(session, args.workspace, args.email, args.yes)
    finally:
        session.close()


if __name__ == "__main__":
    raise SystemExit(main())
