"""Leads go round the people

A new lead is given to the next person in the workspace instead of to whoever
happened to create it, so an enquiry from a form or a forwarded email does not
land on one desk and stay there. Two columns on the workspace: whether it happens
at all, and who was picked last.

Last-picked rather than a count. A count breaks the moment somebody joins or
leaves - the position means a different person - while "the first person with a
higher id than last time, wrapping at the end" keeps the rotation honest without
storing an index into a list that changes.

Revision ID: 0107_round_robin_leads
Revises: 0106_support_sessions
"""

from alembic import op
import sqlalchemy as sa

revision = "0107_round_robin_leads"
down_revision = "0106_support_sessions"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column(
        "tenants",
        sa.Column(
            "round_robin_leads",
            sa.Boolean(),
            nullable=False,
            server_default=sa.text("true"),
        ),
    )
    op.add_column(
        "tenants",
        sa.Column("round_robin_last_user_id", sa.Integer(), nullable=True),
    )


def downgrade() -> None:
    op.drop_column("tenants", "round_robin_last_user_id")
    op.drop_column("tenants", "round_robin_leads")
