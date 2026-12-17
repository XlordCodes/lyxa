"""One lead, one deal, and a deal value that is not 32-bit

Converting a lead was guarded by a read-then-check in the service, so two
conversions arriving together both read "new" and both created a deal: one lead
ended up with two, three of them in one afternoon of testing. A check that can be
raced is not a guarantee, so the guarantee goes in the database.

The duplicates the race created are folded into the earliest deal per lead before
the constraint is added, so this migration can run on a database that already has
them. A duplicate is not deleted silently: it is the later deal of a pair that
should never have existed, and its audit rows stay.

deals.value_cents is widened to bigint in the same migration. A deal above about
2.1 crore answered 500 with NumericValueOutOfRange, which is a data range a
workspace can reach with a single enterprise quote.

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
    # Fold duplicates into the earliest deal per lead. The extra deals are the
    # product of the race this migration exists to stop.
    #
    # Deleting them on their own would leave their Deal create rows pointing at
    # ids that no longer exist - the tombstone problem, arriving through a
    # migration where nobody looks. So the fold writes its own row first, on the
    # deal that survives, naming the one it removed and what it was worth. A
    # migration that changes data leaves the same trail the application does.
    op.execute(
        """
        INSERT INTO audit_logs (tenant_id, actor_id, entity, entity_id, action, changes, meta)
        SELECT d.tenant_id,
               NULL,
               'Deal',
               keep.id,
               'folded_duplicate',
               json_build_object(
                   'duplicate_deal_id', d.id,
                   'value_cents', d.value_cents,
                   'reason', 'one lead may have one deal; this one was created by a race'
               )::json,
               json_build_object('source', 'migration 0065_one_deal_per_lead')::json
        FROM deals d
        JOIN deals keep
          ON keep.lead_id = d.lead_id
         AND keep.id < d.id
        """
    )
    op.execute(
        """
        DELETE FROM deals d
        USING deals keep
        WHERE d.lead_id = keep.lead_id
          AND keep.id < d.id
        """
    )
    op.create_unique_constraint("uq_deals_lead_id", "deals", ["lead_id"])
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
    op.drop_constraint("uq_deals_lead_id", "deals", type_="unique")
