"""one mailbox, one spelling

Email was compared with `=`, so `Admin@example.com` and `admin@example.com` were
two accounts for one mailbox: two workspaces, two admins, and a person who could
not sign in with the spelling they had just registered.

This lowercases every stored address and puts a unique index on lower(email) so
a second one cannot appear. Rows that already differ only by case cannot be
merged by a migration - which of the two people, which password, which
workspace - so the migration stops and names them, and a human decides.

Revision ID: 0083_one_mailbox_one_spelling
Revises: 0082_rename_the_embedding_tag
"""

from alembic import op
import sqlalchemy as sa

revision = "0083_one_mailbox_one_spelling"
down_revision = "0082_rename_the_embedding_tag"
branch_labels = None
depends_on = None


def upgrade() -> None:
    conn = op.get_bind()

    duplicates = conn.execute(
        sa.text(
            """
            SELECT lower(email) AS address, count(*) AS how_many
            FROM users
            GROUP BY lower(email)
            HAVING count(*) > 1
            ORDER BY 1
            """
        )
    ).fetchall()
    if duplicates:
        listed = ", ".join(f"{row.address} x{row.how_many}" for row in duplicates)
        raise RuntimeError(
            "Cannot make email case-insensitive while one mailbox has more than one "
            f"account: {listed}. Merge or delete the duplicate accounts, then run this "
            "migration again. Nothing has been changed."
        )

    # Only the rows that are not already lower case, so a large table is not
    # rewritten for nothing.
    conn.execute(sa.text("UPDATE users SET email = lower(trim(email)) WHERE email <> lower(trim(email))"))

    op.create_index(
        "ix_users_email_lower",
        "users",
        [sa.text("lower(email)")],
        unique=True,
    )


def downgrade() -> None:
    op.drop_index("ix_users_email_lower", table_name="users")
