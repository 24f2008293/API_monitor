"""Login for the monitoring tool: PBKDF2 password hashes + signed session cookie."""
from __future__ import annotations

import hashlib
import hmac
import secrets

from fastapi import Request
from sqlalchemy import select
from sqlalchemy.orm import Session

from .config import settings
from .models import User

ITERATIONS = 240_000


def hash_password(password: str) -> str:
    salt = secrets.token_hex(16)
    digest = hashlib.pbkdf2_hmac("sha256", password.encode(), salt.encode(), ITERATIONS).hex()
    return f"pbkdf2_sha256${ITERATIONS}${salt}${digest}"


def verify_password(password: str, stored: str) -> bool:
    try:
        _, iterations, salt, digest = stored.split("$")
    except ValueError:
        return False
    candidate = hashlib.pbkdf2_hmac("sha256", password.encode(), salt.encode(), int(iterations)).hex()
    return hmac.compare_digest(candidate, digest)


def ensure_admin_user(session: Session) -> None:
    """Create the first login from ADMIN_USERNAME / ADMIN_PASSWORD if no user exists."""
    if session.scalars(select(User)).first() is None:
        session.add(User(username=settings.admin_username, password_hash=hash_password(settings.admin_password)))
        session.commit()


def authenticate(session: Session, username: str, password: str) -> User | None:
    user = session.scalars(select(User).where(User.username == username.strip())).first()
    if user and verify_password(password, user.password_hash):
        return user
    return None


class LoginRequired(Exception):
    """Raised by require_login; the app turns it into a redirect to /login."""


def require_login(request: Request) -> str:
    username = request.session.get("user")
    if not username:
        raise LoginRequired()
    return username
