"""tasks: a thing to do, with a date on it

Revision ID: 0045_tasks
Revises: 0044_lead_provenance
Create Date: 2026-12-15

The CRM could store what a customer said and what they owe, and nothing that said
"call this person back on Thursday". This is that table.

Two constraints carry the meaning rather than the screens: a status is one of
three words, and a done task always has the time it was done. Both are the kind of
thing a second writer - a worker, a migration, a future import - would otherwise
get wrong once.
"""

from typing import Sequence, Union

from alembic import op

from app.core.rls import policy_statements

revision: str = "0045_tasks"
down_revision: Union[str, Sequence[str], None] = "0044_lead_provenance"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.execute(
        """
        CREATE TABLE tasks (
            id SERIAL PRIMARY KEY,
            tenant_id INTEGER NOT NULL,
            owner_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
            created_by INTEGER REFERENCES users(id) ON DELETE SET NULL,
            title VARCHAR(200) NOT NULL,
            notes TEXT,
            due_at TIMESTAMPTZ,
            status VARCHAR(16) NOT NULL DEFAULT 'open',
            completed_at TIMESTAMPTZ,
            contact_id INTEGER REFERENCES contacts(id) ON DELETE CASCADE,
            deal_id INTEGER REFERENCES deals(id) ON DELETE CASCADE,
            lead_id INTEGER REFERENCES leads(id) ON DELETE CASCADE,
            conversation_id INTEGER REFERENCES conversations(id) ON DELETE CASCADE,
            created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
            updated_at TIMESTAMPTZ NOT NULL DEFAULT now(),
            CONSTRAINT ck_tasks_status CHECK (status IN ('open', 'done', 'cancelled')),
            CONSTRAINT ck_tasks_done_has_completion
                CHECK ((status = 'done' AND completed_at IS NOT NULL) OR (status <> 'done'))
        )
        """
    )
    op.execute("CREATE INDEX ix_tasks_owner_due ON tasks (tenant_id, owner_id, status, due_at)")
    op.execute("CREATE INDEX ix_tasks_contact ON tasks (tenant_id, contact_id)")
    op.execute("CREATE INDEX ix_tasks_deal ON tasks (tenant_id, deal_id)")
    op.execute("CREATE INDEX ix_tasks_lead ON tasks (tenant_id, lead_id)")
    op.execute("CREATE INDEX ix_tasks_conversation ON tasks (tenant_id, conversation_id)")
    for statement in policy_statements("tasks", "tenant_id"):
        op.execute(statement)


def downgrade() -> None:
    op.execute("DROP TABLE IF EXISTS tasks")
