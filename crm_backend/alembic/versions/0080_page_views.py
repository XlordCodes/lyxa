"""page views

What a customer looked at on the shop's own site, so the product can answer
"show me everyone who opened the price page three times this week" without
scoring anybody. A view is attributed to a person only when that person's own
browser identifies itself through a form; until then it belongs to a random
visitor id and to nobody.

Revision ID: 0080_page_views
Revises: 0079_webhook_door
"""

import sqlalchemy as sa
from alembic import op

from app.core.rls import drop_statements, policy_statements

revision = "0080_page_views"
down_revision = "0079_webhook_door"


def upgrade() -> None:
    op.create_table(
        "page_views",
        sa.Column("id", sa.BigInteger(), primary_key=True),
        sa.Column("tenant_id", sa.Integer(), nullable=False),
        sa.Column("visitor_id", sa.String(64), nullable=False),
        sa.Column("path", sa.String(512), nullable=False),
        sa.Column("lead_id", sa.Integer(), sa.ForeignKey("leads.id", ondelete="SET NULL"), nullable=True),
        sa.Column(
            "contact_id", sa.Integer(), sa.ForeignKey("contacts.id", ondelete="SET NULL"), nullable=True
        ),
        sa.Column("occurred_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
    )
    op.create_index("ix_page_views_tenant_id", "page_views", ["tenant_id"])
    op.create_index("ix_page_views_page", "page_views", ["tenant_id", "path", "occurred_at"])
    op.create_index("ix_page_views_visitor", "page_views", ["tenant_id", "visitor_id"])
    op.create_index("ix_page_views_lead", "page_views", ["tenant_id", "lead_id"])

    for statement in policy_statements("page_views", "tenant_id"):
        op.execute(statement)


def downgrade() -> None:
    for statement in drop_statements("page_views"):
        op.execute(statement)
    op.drop_index("ix_page_views_lead", table_name="page_views")
    op.drop_index("ix_page_views_visitor", table_name="page_views")
    op.drop_index("ix_page_views_page", table_name="page_views")
    op.drop_index("ix_page_views_tenant_id", table_name="page_views")
    op.drop_table("page_views")
