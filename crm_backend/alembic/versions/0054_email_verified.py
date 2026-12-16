"""when an address was proven to be the person's

Revision ID: 0054_email_verified
Revises: 0053_user_sessions
Create Date: 2026-12-16

Signing up proves nothing about the address somebody typed. This column records
the moment it was proven, and the sign-in path uses it: an account that never
proved its address may sign in for a week after it was created, and after that
it has to.

Everyone who was already here is marked verified at their creation time. They
signed up before this product asked, and locking a running workspace out of its
own account to introduce a rule retroactively would be a worse trade than
grandfathering them.
"""

from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa

revision: str = "0054_email_verified"
down_revision: Union[str, None] = "0053_user_sessions"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column("users", sa.Column("email_verified_at", sa.DateTime(timezone=True), nullable=True))
    op.execute("UPDATE users SET email_verified_at = created_at WHERE email_verified_at IS NULL")


def downgrade() -> None:
    op.drop_column("users", "email_verified_at")
