"""Input validation for API registration."""
from __future__ import annotations

import json
import re
from urllib.parse import urlsplit, urlunsplit

from pydantic import BaseModel, Field, field_validator, model_validator

from .config import settings

ALLOWED_METHODS = ("GET", "HEAD", "OPTIONS", "POST")
EMAIL_RE = re.compile(r"^[^@\s,;]+@[^@\s,;]+\.[^@\s,;]+$")
MAX_RECIPIENTS = 20


def normalize_url(raw: str) -> str:
    """Lower-case scheme and host, drop a trailing slash and fragment, so
    'HTTP://Example.com/api/' and 'http://example.com/api' count as duplicates."""
    parts = urlsplit(raw.strip())
    path = parts.path.rstrip("/") if parts.path not in ("", "/") else ""
    return urlunsplit((parts.scheme.lower(), parts.netloc.lower(), path, parts.query, ""))


class ApiIn(BaseModel):
    name: str = Field(min_length=1, max_length=100)
    url: str = Field(min_length=1, max_length=500)
    method: str = "GET"
    expected_status: int = Field(200, ge=100, le=599)
    timeout_seconds: float = Field(default_factory=lambda: settings.default_timeout_seconds, gt=0, le=60)
    interval_seconds: int = Field(default_factory=lambda: settings.default_interval_seconds, le=86400)
    slow_threshold_ms: int = Field(default_factory=lambda: settings.default_slow_threshold_ms, ge=1, le=120000)
    enabled: bool = True
    headers_json: str | None = None
    expected_json_field: str | None = None
    alert_emails: str | None = None

    @field_validator("name")
    @classmethod
    def _strip_name(cls, v: str) -> str:
        v = v.strip()
        if not v:
            raise ValueError("Name is required")
        return v

    @field_validator("url")
    @classmethod
    def _valid_url(cls, v: str) -> str:
        v = v.strip()
        if any(ch.isspace() for ch in v):
            raise ValueError("URL must not contain spaces")
        parts = urlsplit(v)
        if parts.scheme.lower() not in ("http", "https"):
            raise ValueError("URL must start with http:// or https://")
        if not parts.hostname:
            raise ValueError("URL must include a host name")
        try:
            parts.port  # raises ValueError on a bad port
        except ValueError:
            raise ValueError("URL has an invalid port")
        return normalize_url(v)

    @field_validator("method")
    @classmethod
    def _valid_method(cls, v: str) -> str:
        v = v.strip().upper()
        if v not in ALLOWED_METHODS:
            raise ValueError(f"Method must be one of {', '.join(ALLOWED_METHODS)}")
        return v

    @field_validator("interval_seconds")
    @classmethod
    def _min_interval(cls, v: int) -> int:
        if v < settings.min_interval_seconds:
            raise ValueError(f"Interval must be at least {settings.min_interval_seconds} seconds")
        return v

    @field_validator("headers_json")
    @classmethod
    def _valid_headers(cls, v: str | None) -> str | None:
        if v is None or not v.strip():
            return None
        try:
            data = json.loads(v)
        except ValueError:
            raise ValueError('Headers must be a JSON object, e.g. {"Authorization": "Bearer abc"}')
        if not isinstance(data, dict) or not all(isinstance(k, str) and isinstance(x, str) for k, x in data.items()):
            raise ValueError("Headers must be a JSON object of string keys and string values")
        return json.dumps(data)

    @field_validator("expected_json_field")
    @classmethod
    def _strip_field(cls, v: str | None) -> str | None:
        return v.strip() or None if v else None

    @field_validator("alert_emails")
    @classmethod
    def _valid_emails(cls, v: str | None) -> str | None:
        """Accept addresses separated by commas, semicolons, spaces or new
        lines; store them as 'a@x.com, b@y.com' (duplicates removed)."""
        if v is None or not v.strip():
            return None
        emails: list[str] = []
        for raw in re.split(r"[,;\s]+", v.strip()):
            if not raw:
                continue
            if not EMAIL_RE.match(raw):
                raise ValueError(f"'{raw}' is not a valid email address")
            if raw.lower() not in (e.lower() for e in emails):
                emails.append(raw)
        if len(emails) > MAX_RECIPIENTS:
            raise ValueError(f"At most {MAX_RECIPIENTS} alert email addresses")
        return ", ".join(emails)

    @model_validator(mode="after")
    def _timeout_below_interval(self):
        if self.timeout_seconds >= self.interval_seconds:
            raise ValueError("Timeout must be shorter than the check interval")
        return self


def friendly_errors(exc) -> list[str]:
    """Turn a pydantic ValidationError into readable messages for the form."""
    messages = []
    for err in exc.errors():
        field = ".".join(str(p) for p in err.get("loc", ()) if p != "__root__")
        msg = err.get("msg", "Invalid value").removeprefix("Value error, ")
        label = field.replace("_", " ").capitalize() if field else ""
        messages.append(f"{label}: {msg}" if label else msg)
    return messages
