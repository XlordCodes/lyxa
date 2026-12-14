"""tenant isolation on the tables that had none

Revision ID: 0036_tenant_everywhere
Revises: 0035_ledger_account
Create Date: 2026-12-13

Two kinds of table were outside the policies: one that carries rows of its own
and had no tenant at all, and four that hang off a tenant-scoped parent.

activity_feed is the first kind. It has user_id and nothing else, so its
isolation was whatever the query happened to filter on. It gets a real
tenant_id, backfilled from the user's workspace, because it is a row of its own
with no parent to inherit from. Rows whose user no longer exists cannot be
attributed to a workspace and are deleted: they are unreadable anyway, since the
feed is read per user.

The four child tables are the second kind: invoice_items, message_status,
reply_suggestions and bulk_messages each have a foreign key to a policed parent
and no tenant of their own. They get a policy that asks the parent rather than a
column of their own. That choice is deliberate: a tenant column on a child is a
second copy of the parent's answer, which every INSERT has to keep in step and
which can drift without anything failing. A policy that reads the parent cannot
drift, costs one indexed lookup per row, and is enforced even for a query that
never mentions the parent.
"""

from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa

revision: str = "0036_tenant_everywhere"
down_revision: Union[str, Sequence[str], None] = "0035_ledger_account"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

POLICY_NAME = "tenant_isolation"
BYPASS = "bypass"

# child table -> (its foreign key column, the policed parent, the parent's key)
CHILD_TABLES = [
    ("invoice_items", "invoice_id", "invoices", "id"),
    ("message_status", "message_id", "chat_messages", "id"),
    ("reply_suggestions", "message_id", "chat_messages", "id"),
    ("bulk_messages", "job_id", "bulk_jobs", "id"),
]


def _predicate(column: str, nullable: bool = False) -> str:
    setting = "NULLIF(current_setting('app.current_tenant', true), '')"
    # The inner NULLIF keeps 'bypass' out of the integer cast: Postgres does not
    # promise to short-circuit OR, and a cast that raises on 'bypass' would
    # break every cross-tenant query.
    branches = [f"{setting} = '{BYPASS}'"]
    if nullable:
        branches.append(f"{column} IS NULL")
    branches.append(f"{column} = NULLIF({setting}, '{BYPASS}')::int")
    return "\n            OR ".join(branches)


def _policy_sql(table: str, predicate: str) -> list:
    return [
        f"ALTER TABLE {table} ENABLE ROW LEVEL SECURITY",
        f"ALTER TABLE {table} FORCE ROW LEVEL SECURITY",
        f"DROP POLICY IF EXISTS {POLICY_NAME} ON {table}",
        (
            f"CREATE POLICY {POLICY_NAME} ON {table}\n"
            f"    USING ({predicate})\n"
            f"    WITH CHECK ({predicate})"
        ),
    ]


def _parent_predicate(table: str, column: str, parent: str, parent_key: str) -> str:
    """
    Visible when the row's parent is visible.

    The subquery is itself filtered by the parent's own policy, so the tenant
    check is the parent's, not a copy of it, and the bypass value passes through
    the same way it does everywhere else.
    """
    return (
        f"EXISTS (SELECT 1 FROM {parent} AS parent_row\n"
        f"            WHERE parent_row.{parent_key} = {table}.{column})"
    )


def upgrade() -> None:
    # 1. activity_feed: a tenant of its own, backfilled from the user's workspace.
    op.add_column("activity_feed", sa.Column("tenant_id", sa.Integer(), nullable=True))
    op.execute(
        """
        UPDATE activity_feed AS feed
        SET tenant_id = users.tenant_id
        FROM users
        WHERE feed.user_id = users.id
        """
    )
    # A row with no user is shown to nobody. Both read paths require a non-null
    # user_id: recent_for_user filters on equality, and the tenant feed inner
    # joins users, so a NULL can never match either. The earlier wording here
    # said "rows whose user no longer exists", which cannot happen - user_id has
    # a foreign key to users and deleting a user who still has feed rows is
    # refused - so what this actually removes is system and general activity
    # that was recorded with no actor. Invisible, but not nothing, so the count
    # is printed into the deploy log rather than the rows going quietly.
    # tests/integration/test_activity_feed_unattributed.py holds the invariant
    # this relies on: if a read path ever surfaces such a row, that test fails.
    unattributed = (
        op.get_bind()
        .execute(sa.text("SELECT count(*) FROM activity_feed WHERE tenant_id IS NULL"))
        .scalar()
    )
    print(
        f"0036: deleting {unattributed} activity_feed row(s) that have no user and are "
        "not shown by any read path"
    )
    op.execute("DELETE FROM activity_feed WHERE tenant_id IS NULL")
    op.alter_column("activity_feed", "tenant_id", nullable=False)
    op.create_foreign_key(
        "fk_activity_feed_tenant_id_tenants",
        "activity_feed",
        "tenants",
        ["tenant_id"],
        ["id"],
        ondelete="CASCADE",
    )
    # The feed is always "this workspace's, newest first".
    op.create_index(
        "ix_activity_feed_tenant_created", "activity_feed", ["tenant_id", "created_at"]
    )
    for statement in _policy_sql("activity_feed", _predicate("tenant_id")):
        op.execute(statement)

    # 2. The child tables: ask the parent instead of keeping a second copy.
    for table, column, parent, parent_key in CHILD_TABLES:
        for statement in _policy_sql(table, _parent_predicate(table, column, parent, parent_key)):
            op.execute(statement)


def downgrade() -> None:
    for table, _column, _parent, _parent_key in CHILD_TABLES:
        op.execute(f"DROP POLICY IF EXISTS {POLICY_NAME} ON {table}")
        op.execute(f"ALTER TABLE {table} NO FORCE ROW LEVEL SECURITY")
        op.execute(f"ALTER TABLE {table} DISABLE ROW LEVEL SECURITY")

    op.execute(f"DROP POLICY IF EXISTS {POLICY_NAME} ON activity_feed")
    op.execute("ALTER TABLE activity_feed NO FORCE ROW LEVEL SECURITY")
    op.execute("ALTER TABLE activity_feed DISABLE ROW LEVEL SECURITY")
    op.drop_index("ix_activity_feed_tenant_created", table_name="activity_feed")
    op.drop_constraint("fk_activity_feed_tenant_id_tenants", "activity_feed", type_="foreignkey")
    op.drop_column("activity_feed", "tenant_id")
