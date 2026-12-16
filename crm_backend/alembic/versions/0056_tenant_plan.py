# alembic/versions/0056_tenant_plan.py
"""Which plan a workspace is on

A plan is a fact about the workspace, so it is a column on tenants, not a table:
the catalogue of what each plan allows lives in app/services/plans.py, where a
limit is changed once and every reader agrees.

server_default 'starter' means no existing workspace is left in the ambiguous
state of having no plan at all, and every row that already exists keeps working
exactly as it did.

Revision ID: 0056_tenant_plan
Revises: 0055_mfa
"""

import sqlalchemy as sa
from alembic import op

revision = "0056_tenant_plan"
down_revision = "0055_mfa"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column(
        "tenants",
        sa.Column("plan", sa.String(length=20), nullable=False, server_default="starter"),
    )


def downgrade() -> None:
    op.drop_column("tenants", "plan")
