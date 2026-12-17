"""A member leaving must not delete the business's records

Removing a member failed outright for anyone who had ever done anything: six
foreign keys to users were NO ACTION, so the delete hit audit_logs_actor_id_fkey
and answered 500. Three more were ON DELETE CASCADE on records that belong to
the business rather than to the person - contacts, tasks and leads - so a delete
that did succeed would have taken a departing member's customers, work and
pipeline with it.

The split this migration draws:

- personal rows go with the account: password resets, notifications, legal
  acceptances, sessions, recovery codes (all already CASCADE);
- business records survive, unowned: contacts, tasks, leads, deals, saved
  replies, segments, stored files, export jobs, follow-up dismissals, lead
  provenance, quotes, invoice schedules, bulk jobs, WhatsApp templates,
  workspace modules, consent events, ingest keys and the AI call log;
- the audit trail keeps its history with the actor nulled, and the actor's email
  copied onto the row so the trail still says who acted.

Revision ID: 0058_offboarding
Revises: 0057_invoice_issuer
"""

import sqlalchemy as sa
from alembic import op

revision = "0058_offboarding"
down_revision = "0057_invoice_issuer"
branch_labels = None
depends_on = None

#: Every foreign key to users that must survive its user. Each becomes
#: ON DELETE SET NULL, and the three that were NOT NULL are made nullable first.
SURVIVING = [
    ("activity_feed", "user_id", "activity_feed_user_id_fkey"),
    ("audit_logs", "actor_id", "audit_logs_actor_id_fkey"),
    ("contacts", "owner_id", "contacts_owner_id_fkey"),
    ("tasks", "owner_id", "tasks_owner_id_fkey"),
    ("leads", "owner_id", "leads_owner_id_fkey"),
    ("deals", "seller_id", "deals_seller_id_fkey"),
    ("ai_calls", "user_id", "ai_calls_user_id_fkey"),
    ("ingest_keys", "created_by", "ingest_keys_created_by_fkey"),
]

#: Columns that were NOT NULL and have to allow "nobody" once the person leaves.
NOW_NULLABLE = [
    ("contacts", "owner_id"),
    ("tasks", "owner_id"),
    ("leads", "owner_id"),
]


def upgrade() -> None:
    # The audit trail says who acted. When the actor is gone, the email is what
    # is left of "who", so it is copied onto the row before the row lets go.
    op.add_column("audit_logs", sa.Column("actor_email", sa.String(length=320), nullable=True))
    op.execute(
        """
        UPDATE audit_logs AS a
        SET actor_email = u.email
        FROM users AS u
        WHERE u.id = a.actor_id
        """
    )

    for table, column in NOW_NULLABLE:
        op.alter_column(table, column, existing_type=sa.Integer(), nullable=True)

    # A database can already hold a row pointing at a user that is not there:
    # a fixture, an import, or a delete that was attempted before this
    # migration. Re-adding the constraint over that data fails, so the orphan is
    # cleared first - it says the same thing the constraint will: nobody.
    for table, column, _constraint in SURVIVING:
        op.execute(
            f"""
            UPDATE {table} AS t
            SET {column} = NULL
            WHERE t.{column} IS NOT NULL
              AND NOT EXISTS (SELECT 1 FROM users AS u WHERE u.id = t.{column})
            """
        )

    for table, column, constraint in SURVIVING:
        op.drop_constraint(constraint, table, type_="foreignkey")
        op.create_foreign_key(
            constraint, table, "users", [column], ["id"], ondelete="SET NULL"
        )


def downgrade() -> None:
    # The rows that lost their owner cannot go back to NOT NULL, so the downgrade
    # only restores the constraints. A database with an unowned contact has no
    # honest way back to "every contact has an owner"; that state is what the
    # upgrade was for.
    for table, column, constraint in SURVIVING:
        op.drop_constraint(constraint, table, type_="foreignkey")
        op.create_foreign_key(constraint, table, "users", [column], ["id"])

    op.drop_column("audit_logs", "actor_email")
