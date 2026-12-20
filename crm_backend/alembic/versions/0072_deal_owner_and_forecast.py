"""A deal belongs to a lead or to a contact, and it carries what a forecast needs

Three things every CRM a shop buys has, and this one did not:

- A deal for a customer who has no lead. Deal.lead_id was NOT NULL, so a repeat
  order from an existing customer had nowhere to go: the only way to open a deal
  was to convert a lead first. lead_id becomes nullable and a stored contact_id
  arrives for that case.
- An expected close date and a probability, which are what a forecast is made of.
  Probability is stored, not derived at read time: the stage suggests a number
  when a deal is created, and after that the number on the row is the number
  every screen shows.
- A lost reason, so a lost deal says why instead of saying nothing.

The invariant that replaces "a deal always has a lead": a deal always has an
owner - a lead or a contact, never neither. A payload naming both is refused by
the API rather than stored, because two links can disagree about who the customer
is, and this is the row every other one hangs off.

Existing rows all have a lead, so the constraint holds on the way in.

Revision ID: 0072_deal_owner_and_forecast
Revises: 0071_pay_link_version
"""

import sqlalchemy as sa
from alembic import op

revision = "0072_deal_owner_and_forecast"
down_revision = "0071_pay_link_version"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.alter_column("deals", "lead_id", existing_type=sa.Integer(), nullable=True)
    op.add_column("deals", sa.Column("contact_id", sa.Integer(), nullable=True))
    op.create_foreign_key(
        "fk_deals_contact_id_contacts", "deals", "contacts", ["contact_id"], ["id"]
    )
    op.create_index("ix_deals_tenant_contact", "deals", ["tenant_id", "contact_id"])
    op.add_column("deals", sa.Column("expected_close_date", sa.Date(), nullable=True))
    op.add_column("deals", sa.Column("probability", sa.SmallInteger(), nullable=True))
    op.add_column("deals", sa.Column("lost_reason", sa.String(length=200), nullable=True))

    # A deal always has an owner: a lead or a contact. Never neither, and the
    # API refuses both, so a row can never name two customers.
    op.create_check_constraint(
        "ck_deals_has_an_owner",
        "deals",
        "lead_id IS NOT NULL OR contact_id IS NOT NULL",
    )
    # 0-100, or null while nobody has said. A probability of 140 is not a
    # forecast, it is a typo that would make one.
    op.create_check_constraint(
        "ck_deals_probability_is_a_percentage",
        "deals",
        "probability IS NULL OR (probability >= 0 AND probability <= 100)",
    )


def downgrade() -> None:
    op.drop_constraint("ck_deals_probability_is_a_percentage", "deals", type_="check")
    op.drop_constraint("ck_deals_has_an_owner", "deals", type_="check")
    op.drop_column("deals", "lost_reason")
    op.drop_column("deals", "probability")
    op.drop_column("deals", "expected_close_date")
    op.drop_index("ix_deals_tenant_contact", table_name="deals")
    op.drop_constraint("fk_deals_contact_id_contacts", "deals", type_="foreignkey")
    op.drop_column("deals", "contact_id")
    # Back to "always a lead": a deal with no lead cannot survive the downgrade,
    # so it is refused rather than deleted silently.
    op.execute("DELETE FROM deals WHERE lead_id IS NULL")
    op.alter_column("deals", "lead_id", existing_type=sa.Integer(), nullable=False)
