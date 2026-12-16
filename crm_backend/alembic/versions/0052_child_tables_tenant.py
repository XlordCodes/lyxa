"""tenant_id on the child tables that carry customer data

Revision ID: 0052_child_tables_tenant
Revises: 0051_invoice_schedules
Create Date: 2026-12-16

Five tables held customer data without a tenant of their own: invoice lines, quote
lines, schedule lines, campaign messages and drafted replies. Every read went
through the parent, so the product behaved - but the policy could not filter them,
which meant the app's database role could read another workspace's rows from them
directly.

Each one gets the tenant backfilled from its parent, made NOT NULL once the
backfill is proven, indexed like its siblings, and given the same isolation
policy as every other tenant table. Nothing here widens a policy: a session with
no tenant still reads nothing, and the cross-tenant bypass is the same explicit
per-session one the workers already use.
"""

from typing import Sequence, Union

from alembic import op

from app.core.rls import policy_statements

revision: str = "0052_child_tables_tenant"
down_revision: Union[str, Sequence[str], None] = "0051_invoice_schedules"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

#: child table -> (its parent, the foreign key column, the parent's primary key)
CHILDREN = (
    ("invoice_items", "invoices", "invoice_id"),
    ("quote_items", "quotes", "quote_id"),
    ("invoice_schedule_items", "invoice_schedules", "schedule_id"),
    ("bulk_messages", "bulk_jobs", "job_id"),
    ("reply_suggestions", "chat_messages", "message_id"),
)


def upgrade() -> None:
    for child, parent, fk in CHILDREN:
        op.execute(f"ALTER TABLE {child} ADD COLUMN tenant_id INTEGER")
        # Backfill from the parent. A row whose parent is gone cannot happen - the
        # foreign keys cascade - but an ORPHAN would fail the NOT NULL below
        # rather than being guessed at, which is the right way round.
        op.execute(
            f"""
            UPDATE {child} AS c
               SET tenant_id = p.tenant_id
              FROM {parent} AS p
             WHERE p.id = c.{fk}
            """
        )
        op.execute(f"ALTER TABLE {child} ALTER COLUMN tenant_id SET NOT NULL")
        op.execute(f"CREATE INDEX ix_{child}_tenant_id ON {child} (tenant_id)")
        for statement in policy_statements(child, "tenant_id"):
            op.execute(statement)


def downgrade() -> None:
    from app.core.rls import drop_statements

    for child, _parent, _fk in reversed(CHILDREN):
        for statement in drop_statements(child):
            op.execute(statement)
        op.execute(f"DROP INDEX IF EXISTS ix_{child}_tenant_id")
        op.execute(f"ALTER TABLE {child} DROP COLUMN IF EXISTS tenant_id")
