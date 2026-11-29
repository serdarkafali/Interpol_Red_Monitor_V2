"""Configuration for the web interface, loaded from environment variables."""

from pydantic import AliasChoices, Field, SecretStr, field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

from interpol_observability import LogFormat, LogLevel
from interpol_web.passwords import parse_password_hash


class WebSettings(BaseSettings):
    """Runtime settings of the web interface (ADR 0013).

    Values are read from environment variables prefixed with ``WEB_`` and validated once
    at startup. No file is read: locally, pass the ``.env`` file with
    ``uv run --env-file .env``; in Docker, Compose sets the variables.

    Unlike the other services there is no fallback to the shared ``DATABASE_URL``: that
    one logs in as the owner of the tables, and the web interface must only ever use its
    own read-only user. The photo store keys do fall back to the shared ``STORAGE_*``
    ones: SeaweedFS has a single key today (see ADR 0013).
    """

    model_config = SettingsConfigDict(env_prefix="WEB_", extra="ignore")

    # Secrets: never shown in a log or repr.
    # Logs in as the read-only "web" user (ADR 0013), never as the owner of the tables.
    database_url: SecretStr
    # The single user of the login page (ADR 0016). Only the hash of the password is
    # kept, made with "interpol-web-hash-password"; never the password itself.
    username: str
    password_hash: SecretStr
    # The photo store (ADR 0011); the web service only ever reads from it.
    storage_access_key: SecretStr = Field(
        validation_alias=AliasChoices("WEB_STORAGE_ACCESS_KEY", "STORAGE_ACCESS_KEY")
    )
    storage_secret_key: SecretStr = Field(
        validation_alias=AliasChoices("WEB_STORAGE_SECRET_KEY", "STORAGE_SECRET_KEY")
    )
    storage_endpoint_url: str = "http://localhost:8333"
    storage_bucket: str = "notice-photos"

    # 127.0.0.1: reachable only from this computer. Docker sets 0.0.0.0 inside the
    # container, and Compose publishes the port on 127.0.0.1 of the host only.
    host: str = "127.0.0.1"
    port: int = Field(default=8000, gt=0, lt=65536)
    # A session ends after this long without a page, and after this long in any case.
    session_idle_minutes: int = Field(default=30, gt=0)
    session_max_hours: int = Field(default=12, gt=0)
    # After this many wrong logins in a row, logins are refused for a while.
    login_max_failures: int = Field(default=5, gt=0)
    login_lockout_minutes: int = Field(default=5, gt=0)
    # Send the session cookie only over HTTPS. Off: the interface is served over plain
    # HTTP on 127.0.0.1; turn it on behind an HTTPS proxy.
    cookie_secure: bool = False
    log_level: LogLevel = "INFO"
    log_format: LogFormat = "json"

    @field_validator("password_hash")
    @classmethod
    def _is_a_password_hash(cls, value: SecretStr) -> SecretStr:
        """Fail at startup, not at the first login, if the hash is mistyped."""
        parse_password_hash(value.get_secret_value())
        return value
