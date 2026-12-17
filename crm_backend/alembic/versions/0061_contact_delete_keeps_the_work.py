"""Deleting a customer must not delete the work and the evidence

Three foreign keys to contacts cascaded, so deleting a customer silently took
records that belong to the business or that are evidence of what we were allowed
to do:

- ``tasks.contact_id``: the work somebody still has to do. A task about a
  customer does not stop mattering because the customer record was removed.
- ``consent_events.contact_id``: one grant or revocation, which the model's own
  docstring says the app never deletes. The database was deleting them behind the
  app's back, which loses the evidence that we had permission when we messaged
  somebody.

Both become ON DELETE SET NULL and their columns allow "nobody". The two that
stay CASCADE are deliberate: ``contact_companies`` is a join row with no meaning
without the contact, and ``invoice_reminders`` belong to an invoice, which the
delete route already refuses to leave behind.

A live invoice schedule is neither: it is a standing instruction to bill somebody
who no longer exists, so the delete route refuses while one is active rather than
letting the cascade stop the billing quietly.

Revision ID: 0061_contact_delete
Revises: 0060_quote_revisions
"""

import sqlalchemy as sa
from alembic import op

revision = "0061_contact_delete"
down_revision = "0060_quote_revisions"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.alter_column("tasks", "contact_id", existing_type=sa.Integer(), nullable=True)
    op.alter_column("consent_events", "contact_id", existing_type=sa.Integer(), nullable=True)

    # A row can already point at a contact that is not there: a fixture, an
    # import, or a delete from before this migration. Re-adding the constraint
    # over that data fails, so the orphan is cleared first - it says the same
    # thing the constraint will: nobody.
    for table in ("tasks", "consent_events"):
        op.execute(
            f"""
            UPDATE {table} AS t
            SET contact_id = NULL
            WHERE t.contact_id IS NOT NULL
              AND NOT EXISTS (SELECT 1 FROM contacts AS c WHERE c.id = t.contact_id)
            """
        )

    for table, constraint in (
        ("tasks", "tasks_contact_id_fkey"),
        ("consent_events", "consent_events_contact_id_fkey"),
    ):
        op.drop_constraint(constraint, table, type_="foreignkey")
        op.create_foreign_key(
            constraint, table, "contacts", ["contact_id"], ["id"], ondelete="SET NULL"
        )


def downgrade() -> None:
    for table, constraint in (
        ("tasks", "tasks_contact_id_fkey"),
        ("consent_events", "consent_events_contact_id_fkey"),
    ):
        op.drop_constraint(constraint, table, type_="foreignkey")
        op.create_foreign_key(constraint, table, "contacts", ["contact_id"], ["id"])

    op.alter_column("consent_events", "contact_id", existing_type=sa.Integer(), nullable=False)
    op.alter_column("tasks", "contact_id", existing_type=sa.Integer(), nullable=True)
