# tests/unit/test_tenant_credentials.py
"""
BYON credentials are encrypted at rest: the column holds a Fernet token and the
model hands back the plain value, so no caller has to know.
"""

import pytest
from sqlalchemy import text

from app.core.security import SecurityException, decrypt_value
from app.models import Tenant


def test_credentials_are_stored_encrypted_and_read_back_plain(db_session):
    tenant = Tenant(
        name="Encrypted Workspace",
        resend_api_key="re_live_secret_value",
        wa_access_token="EAAG_secret_token_value",
    )
    db_session.add(tenant)
    db_session.commit()

    stored = db_session.execute(
        text("SELECT resend_api_key, wa_access_token FROM tenants WHERE id = :id"),
        {"id": tenant.id},
    ).one()

    # What sits in the database is a token, not the key.
    assert stored.resend_api_key != "re_live_secret_value"
    assert stored.wa_access_token != "EAAG_secret_token_value"
    assert decrypt_value(stored.resend_api_key) == "re_live_secret_value"
    assert decrypt_value(stored.wa_access_token) == "EAAG_secret_token_value"

    # What the application sees is the plain value.
    db_session.expire_all()
    reloaded = db_session.get(Tenant, tenant.id)
    assert reloaded.resend_api_key == "re_live_secret_value"
    assert reloaded.wa_access_token == "EAAG_secret_token_value"


def test_updating_a_credential_re_encrypts_it(db_session):
    tenant = Tenant(name="Rotating Workspace", resend_api_key="re_first")
    db_session.add(tenant)
    db_session.commit()

    tenant.resend_api_key = "re_second"
    db_session.commit()

    stored = db_session.execute(
        text("SELECT resend_api_key FROM tenants WHERE id = :id"), {"id": tenant.id}
    ).scalar()
    assert stored != "re_second"
    assert decrypt_value(stored) == "re_second"


def test_a_missing_credential_stays_null(db_session):
    tenant = Tenant(name="No Credentials")
    db_session.add(tenant)
    db_session.commit()

    db_session.expire_all()
    reloaded = db_session.get(Tenant, tenant.id)
    assert reloaded.resend_api_key is None
    assert reloaded.wa_access_token is None


def test_reading_a_corrupted_value_raises_instead_of_returning_garbage(db_session):
    tenant = Tenant(name="Corrupt Workspace")
    db_session.add(tenant)
    db_session.commit()

    db_session.execute(
        text("UPDATE tenants SET resend_api_key = 'not-a-fernet-token' WHERE id = :id"),
        {"id": tenant.id},
    )
    db_session.commit()
    db_session.expire_all()

    with pytest.raises(SecurityException):
        _ = db_session.get(Tenant, tenant.id).resend_api_key
