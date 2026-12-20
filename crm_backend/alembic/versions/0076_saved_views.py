"""Saved views: the filters a person uses more than once, named

A view stores the list endpoint's own arguments, so it can only ever show a list
the screen could already show. It is a smart list rather than a saved copy of
rows: the filters are stored, the rows are resolved every time somebody opens it.

``name`` is unique per workspace and screen. Two views called "Hot leads" on the
same screen is how somebody edits the wrong one and loses the filter they meant
to keep.

Revision ID: 0076_saved_views
Revises: 0075_lead_capture_form
"""

import sqlalchemy as sa
from alembic import op

from app.core.rls import drop_statements, policy_statements

revision = "0076_saved_views"
down_revision = "0075_lead_capture_form"


def upgrade() -> None:
    op.create_table(
        "saved_views",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("tenant_id", sa.Integer(), nullable=False),
        sa.Column("entity", sa.String(16), nullable=False),
        sa.Column("name", sa.String(80), nullable=False),
        sa.Column("filters", sa.JSON(), nullable=False),
        sa.Column("created_by", sa.Integer(), sa.ForeignKey("users.id", ondelete="SET NULL"), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.CheckConstraint("entity IN ('leads', 'deals', 'contacts')", name="ck_saved_views_entity"),
        sa.UniqueConstraint("tenant_id", "entity", "name", name="uq_saved_views_tenant_entity_name"),
    )
    op.create_index("ix_saved_views_tenant_id", "saved_views", ["tenant_id"])

    for statement in policy_statements("saved_views", "tenant_id"):
        op.execute(statement)


def downgrade() -> None:
    for statement in drop_statements("saved_views"):
        op.execute(statement)
    op.drop_index("ix_saved_views_tenant_id", table_name="saved_views")
    op.drop_table("saved_views")
