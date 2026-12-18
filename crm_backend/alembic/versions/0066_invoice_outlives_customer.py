"""An invoice outlives the customer it was issued to

Deleting a customer with invoices in their name was refused, and the refusal told
the person to void or reassign them. Voiding is only right for an invoice issued
in error, and reassigning means inventing a customer to hold somebody else's
history. Neither is an answer to "this person asked us to delete them".

An invoice is a money record: it keeps the name it was issued under, and that
name is already stored on the row (recipient_name). What was missing was the
permission for the reference to the customer to go, so this migration:

- fills recipient_name from the customer for every invoice that has none, so no
  invoice loses the name it was issued under when the customer goes;
- drops NOT NULL on invoices.contact_id;
- recreates the foreign key with ON DELETE SET NULL, so the database itself
  detaches the invoice instead of refusing the delete.

Reported rather than repaired: any invoice whose recipient_name is empty and
whose customer has no name. It is left as it is and counted in the log, because
guessing a name on a money record is not a migration's call.

Revision ID: 0066_invoice_outlives_customer
Revises: 0065_one_deal_per_lead
"""

import logging

import sqlalchemy as sa
from alembic import op

revision = "0066_invoice_outlives_customer"
down_revision = "0065_one_deal_per_lead"
branch_labels = None
depends_on = None

log = logging.getLogger("alembic.runtime.migration")


def upgrade() -> None:
    bind = op.get_bind()

    nameless = bind.execute(
        sa.text(
            "SELECT count(*) FROM invoices i JOIN contacts c ON c.id = i.contact_id "
            "WHERE i.recipient_name IS NULL AND (c.name IS NULL OR btrim(c.name) = '')"
        )
    ).scalar()
    if nameless:
        log.warning(
            "%s invoice(s) have no recipient_name and a customer with no name. "
            "Left as they are: a name invented here would be a guess on a money "
            "record.",
            nameless,
        )

    bind.execute(
        sa.text(
            "UPDATE invoices SET recipient_name = c.name "
            "FROM contacts c "
            "WHERE invoices.contact_id = c.id AND invoices.recipient_name IS NULL "
            "AND c.name IS NOT NULL"
        )
    )

    op.alter_column("invoices", "contact_id", existing_type=sa.Integer(), nullable=True)
    op.drop_constraint("invoices_contact_id_fkey", "invoices", type_="foreignkey")
    op.create_foreign_key(
        "invoices_contact_id_fkey",
        "invoices",
        "contacts",
        ["contact_id"],
        ["id"],
        ondelete="SET NULL",
    )


def downgrade() -> None:
    # Going back means every invoice needs a customer again, which cannot be
    # invented. The rows that would break it are refused by the constraint, so
    # the downgrade says what it cannot do instead of quietly failing halfway.
    bind = op.get_bind()
    orphans = bind.execute(
        sa.text("SELECT count(*) FROM invoices WHERE contact_id IS NULL")
    ).scalar()
    if orphans:
        raise RuntimeError(
            f"{orphans} invoice(s) have no customer any more, so this downgrade "
            "cannot restore the NOT NULL constraint. Give them a customer first."
        )
    op.drop_constraint("invoices_contact_id_fkey", "invoices", type_="foreignkey")
    op.create_foreign_key(
        "invoices_contact_id_fkey", "invoices", "contacts", ["contact_id"], ["id"]
    )
    op.alter_column("invoices", "contact_id", existing_type=sa.Integer(), nullable=False)
