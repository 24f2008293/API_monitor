"""Application settings, read from environment variables (or a .env file).

Secrets such as SMTP_PASSWORD and SECRET_KEY live only in .env, which is
listed in .gitignore. See .env.example for every option.
"""
from __future__ import annotations

import os
from dataclasses import dataclass, field
from zoneinfo import ZoneInfo

from dotenv import load_dotenv

load_dotenv()


def _bool(name: str, default: bool) -> bool:
    value = os.getenv(name)
    if value is None:
        return default
    return value.strip().lower() in {"1", "true", "yes", "on"}


def _list(name: str) -> list[str]:
    return [item.strip() for item in os.getenv(name, "").split(",") if item.strip()]


@dataclass
class Settings:
    database_url: str = os.getenv("DATABASE_URL", "sqlite:///monitor.db")
    timezone: str = os.getenv("APP_TIMEZONE", "Asia/Kolkata")

    # monitoring defaults
    default_interval_seconds: int = int(os.getenv("DEFAULT_INTERVAL_SECONDS", "300"))
    default_timeout_seconds: float = float(os.getenv("DEFAULT_TIMEOUT_SECONDS", "10"))
    default_slow_threshold_ms: int = int(os.getenv("DEFAULT_SLOW_THRESHOLD_MS", "1000"))
    min_interval_seconds: int = int(os.getenv("MIN_INTERVAL_SECONDS", "10"))
    failure_threshold: int = int(os.getenv("FAILURE_THRESHOLD", "3"))
    retry_delay_seconds: float = float(os.getenv("RETRY_DELAY_SECONDS", "5"))
    # one reminder email if an API is still DOWN this many minutes after the
    # first alert; 0 turns reminders off
    reminder_after_minutes: int = int(os.getenv("REMINDER_AFTER_MINUTES", "0"))
    scheduler_enabled: bool = _bool("SCHEDULER_ENABLED", True)

    # email
    email_mode: str = os.getenv("EMAIL_MODE", "file")  # "smtp" or "file"
    smtp_host: str = os.getenv("SMTP_HOST", "")
    smtp_port: int = int(os.getenv("SMTP_PORT", "587"))
    smtp_user: str = os.getenv("SMTP_USER", "")
    smtp_password: str = os.getenv("SMTP_PASSWORD", "")
    smtp_use_tls: bool = _bool("SMTP_USE_TLS", True)
    alert_from: str = os.getenv("ALERT_FROM", "api-monitor@example.com")
    alert_to: list[str] = field(default_factory=lambda: _list("ALERT_TO") or ["dev-team@example.com"])
    outbox_dir: str = os.getenv("OUTBOX_DIR", "outbox")

    # optional chat alert (stretch goal): Slack or Microsoft Teams incoming webhook
    webhook_url: str = os.getenv("WEBHOOK_URL", "")

    # web login
    secret_key: str = os.getenv("SECRET_KEY", "change-me-in-env")
    admin_username: str = os.getenv("ADMIN_USERNAME", "admin")
    admin_password: str = os.getenv("ADMIN_PASSWORD", "admin123")

    @property
    def tz(self) -> ZoneInfo:
        return ZoneInfo(self.timezone)


settings = Settings()
