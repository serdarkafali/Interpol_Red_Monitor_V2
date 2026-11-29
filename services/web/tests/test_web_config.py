"""Tests of the web interface's settings."""

import pytest
from pydantic import ValidationError

from interpol_web.config import WebSettings
from interpol_web.passwords import hash_password

PASSWORD_HASH = hash_password("made-up-password")

VARIABLES = (
    "WEB_DATABASE_URL",
    "WEB_USERNAME",
    "WEB_PASSWORD_HASH",
    "WEB_HOST",
    "WEB_PORT",
    "WEB_LOG_LEVEL",
    "WEB_LOG_FORMAT",
    "DATABASE_URL",
    "WEB_STORAGE_ACCESS_KEY",
    "WEB_STORAGE_SECRET_KEY",
    "WEB_STORAGE_ENDPOINT_URL",
    "WEB_STORAGE_BUCKET",
    "STORAGE_ACCESS_KEY",
    "STORAGE_SECRET_KEY",
)


@pytest.fixture(autouse=True)
def clean_environment(monkeypatch: pytest.MonkeyPatch) -> None:
    """Start every test without any of the variables, whatever the machine has."""
    for name in VARIABLES:
        monkeypatch.delenv(name, raising=False)


@pytest.fixture
def required(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("WEB_DATABASE_URL", "postgresql+psycopg://web:made-up@db/interpol")
    monkeypatch.setenv("WEB_USERNAME", "admin")
    monkeypatch.setenv("WEB_PASSWORD_HASH", PASSWORD_HASH)
    monkeypatch.setenv("STORAGE_ACCESS_KEY", "made-up-key")
    monkeypatch.setenv("STORAGE_SECRET_KEY", "made-up-secret")


@pytest.mark.usefixtures("required")
def test_settings_come_from_web_variables_with_defaults() -> None:
    settings = WebSettings()

    assert settings.username == "admin"
    assert settings.password_hash.get_secret_value() == PASSWORD_HASH
    assert (settings.session_idle_minutes, settings.session_max_hours) == (30, 12)
    assert (settings.login_max_failures, settings.login_lockout_minutes) == (5, 5)
    assert settings.cookie_secure is False
    assert (settings.host, settings.port) == ("127.0.0.1", 8000)
    assert (settings.log_level, settings.log_format) == ("INFO", "json")


@pytest.mark.usefixtures("required")
def test_secrets_never_show_in_the_repr() -> None:
    text = repr(WebSettings())

    assert "made-up" not in text
    assert PASSWORD_HASH not in text


def test_the_shared_database_url_is_never_used(monkeypatch: pytest.MonkeyPatch) -> None:
    # The shared URL logs in as the owner of the tables; the web interface must not
    # fall back to it when its own read-only URL is missing.
    monkeypatch.setenv("DATABASE_URL", "postgresql+psycopg://interpol:made-up@db/interpol")
    monkeypatch.setenv("WEB_USERNAME", "admin")
    monkeypatch.setenv("WEB_PASSWORD_HASH", PASSWORD_HASH)

    with pytest.raises(ValidationError, match="database_url"):
        WebSettings()


@pytest.mark.usefixtures("required")
@pytest.mark.parametrize("port", ["0", "65536", "abc"])
def test_an_invalid_port_stops_the_start(monkeypatch: pytest.MonkeyPatch, port: str) -> None:
    monkeypatch.setenv("WEB_PORT", port)

    with pytest.raises(ValidationError, match="port"):
        WebSettings()


@pytest.mark.usefixtures("required")
def test_the_store_keys_fall_back_to_the_shared_ones() -> None:
    settings = WebSettings()

    assert settings.storage_access_key.get_secret_value() == "made-up-key"
    assert (settings.storage_endpoint_url, settings.storage_bucket) == (
        "http://localhost:8333",
        "notice-photos",
    )


@pytest.mark.usefixtures("required")
def test_own_store_keys_win_over_the_shared_ones(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("WEB_STORAGE_ACCESS_KEY", "own-key")

    assert WebSettings().storage_access_key.get_secret_value() == "own-key"


@pytest.mark.usefixtures("required")
@pytest.mark.parametrize("value", ["made-up-password", "scrypt:16384:8:1:abc", ""])
def test_a_mistyped_password_hash_stops_the_start(
    monkeypatch: pytest.MonkeyPatch, value: str
) -> None:
    monkeypatch.setenv("WEB_PASSWORD_HASH", value)

    with pytest.raises(ValidationError, match="password_hash"):
        WebSettings()
