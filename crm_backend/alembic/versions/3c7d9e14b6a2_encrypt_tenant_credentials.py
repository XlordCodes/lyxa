"""encrypt tenant BYON credentials at rest

Revision ID: 3c7d9e14b6a2
Revises: 9f2c1a7b4e10
Create Date: 2026-12-10

tenants.resend_api_key and tenants.wa_access_token were stored as plain text.
They now hold Fernet tokens produced by app.core.security, and the Tenant model
exposes them through properties, so the rest of the code is unchanged.

This migration encrypts the rows that are still plain text. It is safe to run
twice: anything that already decrypts is left alone.

If ENCRYPTION_KEY is lost, the stored credentials cannot be recovered and each
tenant has to re-enter their Resend and Meta keys. Nothing else is affected.
"""

import sqlalchemy as sa
from alembic import op

revision = "3c7d9e14b6a2"
down_revision = "9f2c1a7b4e10"
branch_labels = None
depends_on = None

COLUMNS = ("resend_api_key", "wa_access_token")


def _already_encrypted(value: str, decrypt) -> bool:
    try:
        decrypt(value)
        return True
    except Exception:
        return False


def upgrade() -> None:
    from app.core.security import decrypt_value, encrypt_value

    conn = op.get_bind()
    rows = conn.execute(
        sa.text("SELECT id, resend_api_key, wa_access_token FROM tenants")
    ).fetchall()

    for row in rows:
        for column in COLUMNS:
            value = getattr(row, column)
            if not value:
                continue
            if _already_encrypted(value, decrypt_value):
                continue
            conn.execute(
                sa.text(f"UPDATE tenants SET {column} = :value WHERE id = :id"),
                {"value": encrypt_value(value), "id": row.id},
            )


def downgrade() -> None:
    from app.core.security import decrypt_value

    conn = op.get_bind()
    rows = conn.execute(
        sa.text("SELECT id, resend_api_key, wa_access_token FROM tenants")
    ).fetchall()

    for row in rows:
        for column in COLUMNS:
            value = getattr(row, column)
            if not value:
                continue
            try:
                plain = decrypt_value(value)
            except Exception:
                continue
            conn.execute(
                sa.text(f"UPDATE tenants SET {column} = :value WHERE id = :id"),
                {"value": plain, "id": row.id},
            )
