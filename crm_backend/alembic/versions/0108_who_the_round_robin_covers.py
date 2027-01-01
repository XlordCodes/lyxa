"""Who the round robin covers

Three things the rotation was missing, and they answer different questions.

**Does the workspace assign round robin at all?** Already a column
(``tenants.round_robin_leads``); the product now names it that way.

**Is this person in the pool?** ``users.in_lead_pool``, an admin's decision made
once: somebody who never carries leads is left out and stops being dealt any.
On by default, because every member is in the pool until an admin says otherwise.

**Can they take one right now?** ``users.assignment_status``, "available" or
"away": a temporary state the person sets for themselves, so a week's leave does
not need an admin to edit the rule and then edit it back.

And ``tenants.lead_assignment_fallback_user_id``: who takes a lead when nobody in
the pool is available. Skipped when they are away too - a lead parked on somebody
who cannot act on it is worse than one that says nobody has it.

Revision ID: 0108_round_robin_covers
Revises: 0107_round_robin_leads
"""

from alembic import op
import sqlalchemy as sa

revision = "0108_round_robin_covers"
down_revision = "0107_round_robin_leads"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column(
        "users",
        sa.Column(
            "in_lead_pool",
            sa.Boolean(),
            nullable=False,
            server_default=sa.text("true"),
        ),
    )
    op.add_column(
        "users",
        sa.Column(
            "assignment_status",
            sa.String(length=16),
            nullable=False,
            server_default="available",
        ),
    )
    op.add_column(
        "tenants",
        sa.Column("lead_assignment_fallback_user_id", sa.Integer(), nullable=True),
    )


def downgrade() -> None:
    op.drop_column("tenants", "lead_assignment_fallback_user_id")
    op.drop_column("users", "assignment_status")
    op.drop_column("users", "in_lead_pool")
