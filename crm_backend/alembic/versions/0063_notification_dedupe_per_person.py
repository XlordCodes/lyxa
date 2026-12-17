"""A dedupe key is per person, not per workspace

A notification that goes to every admin shares one dedupe key, and the old
unique constraint was on (tenant_id, dedupe_key). The first insert took the key
and the second recipient collided with it, so the whole batch rolled back: a
workspace-wide alert wrote nothing at all, silently.

The key means "this person has already been told this", so the uniqueness is on
(tenant_id, user_id, dedupe_key). Rows with no key are unaffected.

Nothing is backfilled: no row exists that the old constraint let through twice.

Revision ID: 0063_notif_dedupe_per_user
Revises: 0062_quote_supersedes
"""

from alembic import op

revision = "0063_notif_dedupe_per_user"
down_revision = "0062_quote_supersedes"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.drop_constraint(
        "uq_notifications_tenant_dedupe", "notifications", type_="unique"
    )
    op.create_index(
        "uq_notifications_tenant_user_dedupe",
        "notifications",
        ["tenant_id", "user_id", "dedupe_key"],
        unique=True,
        postgresql_where=__import__("sqlalchemy").text("dedupe_key IS NOT NULL"),
    )


def downgrade() -> None:
    op.drop_index("uq_notifications_tenant_user_dedupe", table_name="notifications")
    op.create_unique_constraint(
        "uq_notifications_tenant_dedupe",
        "notifications",
        ["tenant_id", "dedupe_key"],
    )
