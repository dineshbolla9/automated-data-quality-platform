"""Core settings, read from environment variables (prefix APP_).

No secret has a usable default: APP_SECRET_KEY must be set explicitly, and
production refuses to start with insecure cookie or e-mail settings.
"""

from __future__ import annotations

import os
from dataclasses import dataclass, field

_ENVIRONMENTS = {"development", "test", "production"}


class ConfigError(RuntimeError):
    pass


def _bool(value: str | None, default: bool) -> bool:
    if value is None or value == "":
        return default
    return value.strip().lower() in {"1", "true", "yes", "on"}


@dataclass(frozen=True)
class CoreSettings:
    database_url: str
    secret_key: str
    app_base_url: str
    environment: str = "development"
    cookie_secure: bool = True
    session_lifetime_seconds: int = 8 * 3600
    smtp_host: str = "localhost"
    smtp_port: int = 1025
    smtp_from: str = "no-reply@localhost"
    smtp_username: str | None = None
    smtp_password: str | None = field(default=None, repr=False)
    smtp_starttls: bool = False
    auth_rate_limit: int = 10  # requests per window per client IP on auth endpoints
    api_rate_limit: int = 600  # requests per window per principal on API endpoints
    rate_limit_window_seconds: int = 60
    trusted_proxy: bool = False  # honour X-Forwarded-For only behind a trusted proxy

    def __post_init__(self) -> None:
        if self.environment not in _ENVIRONMENTS:
            raise ConfigError(f"APP_ENV must be one of {sorted(_ENVIRONMENTS)}")
        if len(self.secret_key) < 32:
            raise ConfigError("APP_SECRET_KEY must be at least 32 characters (generate one with `openssl rand -hex 32`)")
        if not self.database_url.startswith("postgresql+psycopg://"):
            raise ConfigError("APP_DATABASE_URL must use the postgresql+psycopg:// driver")
        if self.environment == "production":
            if not self.cookie_secure:
                raise ConfigError("APP_COOKIE_SECURE must be true in production (HTTPS only)")
            if not self.app_base_url.startswith("https://"):
                raise ConfigError("APP_BASE_URL must be an https:// URL in production")
            if self.smtp_from.endswith("@localhost"):
                raise ConfigError("APP_SMTP_FROM must be a real sender address in production (verification e-mails would be rejected)")

    @property
    def sync_database_url(self) -> str:
        return self.database_url

    @classmethod
    def from_env(cls) -> CoreSettings:
        missing = [k for k in ("APP_DATABASE_URL", "APP_SECRET_KEY") if not os.getenv(k)]
        if missing:
            raise ConfigError(f"missing required environment variables: {missing}")
        env = os.getenv("APP_ENV", "development")
        if env == "production" and not os.getenv("APP_SMTP_HOST"):
            raise ConfigError("APP_SMTP_HOST must be set in production: accounts cannot be verified without e-mail")
        return cls(
            database_url=os.environ["APP_DATABASE_URL"],
            secret_key=os.environ["APP_SECRET_KEY"],
            app_base_url=os.getenv("APP_BASE_URL", "http://localhost:3000").rstrip("/"),
            environment=env,
            cookie_secure=_bool(os.getenv("APP_COOKIE_SECURE"), default=env == "production"),
            session_lifetime_seconds=int(os.getenv("APP_SESSION_LIFETIME_SECONDS", str(8 * 3600))),
            smtp_host=os.getenv("APP_SMTP_HOST", "localhost"),
            smtp_port=int(os.getenv("APP_SMTP_PORT", "1025")),
            smtp_from=os.getenv("APP_SMTP_FROM", "no-reply@localhost"),
            smtp_username=os.getenv("APP_SMTP_USERNAME") or None,
            smtp_password=os.getenv("APP_SMTP_PASSWORD") or None,
            smtp_starttls=_bool(os.getenv("APP_SMTP_STARTTLS"), default=False),
            auth_rate_limit=int(os.getenv("APP_AUTH_RATE_LIMIT", "10")),
            api_rate_limit=int(os.getenv("APP_API_RATE_LIMIT", "600")),
            rate_limit_window_seconds=int(os.getenv("APP_RATE_LIMIT_WINDOW_SECONDS", "60")),
            trusted_proxy=_bool(os.getenv("APP_TRUSTED_PROXY"), default=False),
        )
