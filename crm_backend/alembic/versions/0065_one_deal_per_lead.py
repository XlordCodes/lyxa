"""One lead converts once, and a deal value that is not 32-bit

Converting a lead was guarded by a read-then-check: read the lead, refuse if it
says converted, otherwise create a deal and write the status. Two conversions
arriving together both read "new" and both created a deal, so one lead ended up
with two deals that both claimed to be its conversion.

The guarantee belongs in the database, but not on lead_id alone: a lead may have
several deals (the model says so, and the pipeline creates them), and a blanket
unique constraint would forbid the product its own rule. What may happen once is
the conversion, so the constraint is a partial unique index on the deals a
conversion created.

Existing data: deals have no record of which one a conversion created, so the
earliest deal of each converted lead is marked as its conversion deal. A lead
with more than one deal gets an audit row naming the others - reported, not
deleted, because deleting a deal somebody may have worked is not a migration's
call.

deals.value_cents is widened to bigint in the same migration. A 32-bit cent value
tops out around 2.1 crore and one enterprise quote answered 500 with
NumericValueOutOfRange.

Revision ID: 0065_one_deal_per_lead
Revises: 0064_quote_number_counter
"""

import sqlalchemy as sa
from alembic import op

revision = "0065_one_deal_per_lead"
down_revision = "0064_quote_number_counter"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column(
        "deals",
        sa.Column(
            "converted_from_lead",
            sa.Boolean(),
            nullable=False,
            server_default=sa.text("false"),
        ),
    )

    # The earliest deal of a lead that is already converted is the one the
    # conversion made; anything later was either the race or a deal somebody
    # opened on the same lead, and the second case is allowed.
    op.execute(
        """
        UPDATE deals SET converted_from_lead = true
        WHERE id IN (
            SELECT min(d.id)
            FROM deals d
            JOIN leads l ON l.id = d.lead_id
            WHERE l.status = 'converted'
            GROUP BY d.lead_id
        )
        """
    )

    # A converted lead with more than one deal is the race, or a deal opened by
    # hand. Either way it is a fact somebody should be able to see rather than a
    # row this migration quietly removes.
    op.execute(
        """
        INSERT INTO audit_logs (tenant_id, actor_id, entity, entity_id, action, changes, meta)
        SELECT d.tenant_id,
               NULL,
               'Lead',
               d.lead_id,
               'converted_with_extra_deals',
               json_build_object(
                   'conversion_deal_id', (SELECT min(x.id) FROM deals x WHERE x.lead_id = d.lead_id),
                   'other_deal_ids', (SELECT json_agg(x.id ORDER BY x.id) FROM deals x WHERE x.lead_id = d.lead_id AND x.id <> (SELECT min(y.id) FROM deals y WHERE y.lead_id = d.lead_id)),
                   'reason', 'a lead should convert once; these deals exist alongside its conversion'
               )::json,
               json_build_object('source', 'migration 0065_one_deal_per_lead')::json
        FROM deals d
        WHERE d.lead_id IN (SELECT lead_id FROM deals GROUP BY lead_id HAVING count(*) > 1)
        GROUP BY d.tenant_id, d.lead_id
        """
    )

    op.create_index(
        "uq_deals_converted_lead",
        "deals",
        ["lead_id"],
        unique=True,
        postgresql_where=sa.text("converted_from_lead"),
    )
    op.alter_column(
        "deals",
        "value_cents",
        existing_type=sa.Integer(),
        type_=sa.BigInteger(),
        existing_nullable=False,
    )


def downgrade() -> None:
    op.alter_column(
        "deals",
        "value_cents",
        existing_type=sa.BigInteger(),
        type_=sa.Integer(),
        existing_nullable=False,
    )
    op.drop_index("uq_deals_converted_lead", table_name="deals")
    op.drop_column("deals", "converted_from_lead")
