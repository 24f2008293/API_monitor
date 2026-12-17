"""Database tables.

monitored_apis  - the registered endpoints and their current alert state
checks          - one row per HTTP check (status code, response time, result)
incidents       - one row per DOWN period (start, detection, recovery)
alert_logs      - every alert email attempted, with success/failure
users           - logins for the monitoring tool
"""
from __future__ import annotations

from datetime import datetime

from sqlalchemy import Boolean, DateTime, Float, ForeignKey, Index, Integer, String, Text
from sqlalchemy.orm import Mapped, mapped_column, relationship

from .db import Base
from .timeutil import utcnow


class MonitoredApi(Base):
    __tablename__ = "monitored_apis"

    id: Mapped[int] = mapped_column(primary_key=True)
    name: Mapped[str] = mapped_column(String(100), unique=True)
    url: Mapped[str] = mapped_column(String(500), unique=True)
    method: Mapped[str] = mapped_column(String(10), default="GET")
    expected_status: Mapped[int] = mapped_column(Integer, default=200)
    timeout_seconds: Mapped[float] = mapped_column(Float, default=10)
    interval_seconds: Mapped[int] = mapped_column(Integer, default=300)
    slow_threshold_ms: Mapped[int] = mapped_column(Integer, default=1000)
    enabled: Mapped[bool] = mapped_column(Boolean, default=True)

    # stretch goals: custom headers (JSON object) and a required JSON field
    headers_json: Mapped[str | None] = mapped_column(Text, nullable=True)
    expected_json_field: Mapped[str | None] = mapped_column(String(200), nullable=True)

    # optional per-API alert recipients (comma-separated); empty = use ALERT_TO
    alert_emails: Mapped[str | None] = mapped_column(Text, nullable=True)

    # current state (updated after every check)
    last_result: Mapped[str] = mapped_column(String(10), default="UNKNOWN")  # UP / SLOW / DOWN / UNKNOWN
    alert_state: Mapped[str] = mapped_column(String(10), default="UP")  # UP / DOWN (declared)
    consecutive_failures: Mapped[int] = mapped_column(Integer, default=0)
    first_failure_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    last_status_code: Mapped[int | None] = mapped_column(Integer, nullable=True)
    last_response_ms: Mapped[float | None] = mapped_column(Float, nullable=True)
    last_error: Mapped[str | None] = mapped_column(Text, nullable=True)
    last_checked_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)

    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)

    checks: Mapped[list["Check"]] = relationship(back_populates="api", cascade="all, delete-orphan")
    incidents: Mapped[list["Incident"]] = relationship(back_populates="api", cascade="all, delete-orphan")
    alerts: Mapped[list["AlertLog"]] = relationship(back_populates="api", cascade="all, delete-orphan")

    @property
    def recipient_list(self) -> list[str]:
        return [e.strip() for e in (self.alert_emails or "").split(",") if e.strip()]

    @property
    def display_status(self) -> str:
        """What the dashboard shows."""
        if not self.enabled:
            return "DISABLED"
        if self.alert_state == "DOWN":
            return "DOWN"
        if self.last_result == "DOWN":  # failing, but not yet 3 in a row
            return "FAILING"
        return self.last_result


class Check(Base):
    __tablename__ = "checks"
    __table_args__ = (Index("ix_checks_api_time", "api_id", "checked_at"),)

    id: Mapped[int] = mapped_column(primary_key=True)
    api_id: Mapped[int] = mapped_column(ForeignKey("monitored_apis.id", ondelete="CASCADE"))
    checked_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)
    status_code: Mapped[int | None] = mapped_column(Integer, nullable=True)
    response_ms: Mapped[float | None] = mapped_column(Float, nullable=True)
    result: Mapped[str] = mapped_column(String(10))  # UP / SLOW / DOWN
    error: Mapped[str | None] = mapped_column(Text, nullable=True)
    manual: Mapped[bool] = mapped_column(Boolean, default=False)

    api: Mapped[MonitoredApi] = relationship(back_populates="checks")


class Incident(Base):
    __tablename__ = "incidents"

    id: Mapped[int] = mapped_column(primary_key=True)
    api_id: Mapped[int] = mapped_column(ForeignKey("monitored_apis.id", ondelete="CASCADE"))
    started_at: Mapped[datetime] = mapped_column(DateTime)  # first failed check
    detected_at: Mapped[datetime] = mapped_column(DateTime)  # Nth failed check -> declared DOWN
    resolved_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    reminder_sent_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    status_code: Mapped[int | None] = mapped_column(Integer, nullable=True)
    error: Mapped[str | None] = mapped_column(Text, nullable=True)

    api: Mapped[MonitoredApi] = relationship(back_populates="incidents")


class AlertLog(Base):
    __tablename__ = "alert_logs"

    id: Mapped[int] = mapped_column(primary_key=True)
    api_id: Mapped[int | None] = mapped_column(ForeignKey("monitored_apis.id", ondelete="CASCADE"), nullable=True)
    incident_id: Mapped[int | None] = mapped_column(ForeignKey("incidents.id", ondelete="SET NULL"), nullable=True)
    alert_type: Mapped[str] = mapped_column(String(20))  # DOWN / RECOVERY
    sent_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)
    recipients: Mapped[str] = mapped_column(Text)
    subject: Mapped[str] = mapped_column(String(300))
    body: Mapped[str] = mapped_column(Text)
    channel: Mapped[str] = mapped_column(String(20))  # smtp / file
    success: Mapped[bool] = mapped_column(Boolean)
    error: Mapped[str | None] = mapped_column(Text, nullable=True)

    api: Mapped[MonitoredApi | None] = relationship(back_populates="alerts")


class User(Base):
    __tablename__ = "users"

    id: Mapped[int] = mapped_column(primary_key=True)
    username: Mapped[str] = mapped_column(String(50), unique=True)
    password_hash: Mapped[str] = mapped_column(String(200))
