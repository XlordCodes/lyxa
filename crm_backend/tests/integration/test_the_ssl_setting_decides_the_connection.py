# The SSL setting decides the connection, not the URL
#
# The class: a check reading one source while the thing it checks reads another.
# app/main.py warns when DATABASE_SSLMODE is not a verifying mode, and that warning
# is only honest if the setting is what the connection actually uses. If a URL
# carrying its own sslmode could override the setting, a deployment could have
# sslmode=disable in DATABASE_URL, DATABASE_SSLMODE=verify-full in its settings,
# no warning, and a plaintext connection.
#
# It does not: the engine is built with connect_args, and connect_args are applied
# after the URL's own parameters, so the setting wins. This test pins that, because
# the silence of the warning rests on it.
#
# No warning change is needed, and none was made: when the setting is unset the
# warning fires anyway, which is the noisy-but-safe direction.

from sqlalchemy import create_engine, text

from app.core.config import settings
from app.database import ssl_connect_args


def test_the_setting_overrides_a_contradictory_url(monkeypatch):
    # An invalid mode in the URL: if the URL won, the driver would reject it and
    # the connection would fail. It connects, so the setting won.
    monkeypatch.setattr(settings, "DATABASE_SSLMODE", "disable")
    monkeypatch.setattr(settings, "DATABASE_SSLROOTCERT", None)
    url = settings.DATABASE_URL + "&sslmode=bogus-not-a-mode"

    engine = create_engine(url, connect_args=ssl_connect_args())
    try:
        with engine.connect() as connection:
            assert connection.execute(text("select 1")).scalar() == 1
    finally:
        engine.dispose()


def test_nothing_is_passed_when_the_settings_are_unset(monkeypatch):
    """Unset means the driver's default, not a silent change to how it connects."""
    monkeypatch.setattr(settings, "DATABASE_SSLMODE", None)
    monkeypatch.setattr(settings, "DATABASE_SSLROOTCERT", None)

    assert ssl_connect_args() == {}
