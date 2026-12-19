"""Authentication, password hashing (scrypt), and session token management."""

from __future__ import annotations

import hashlib
import hmac
import secrets
import uuid
from datetime import datetime, timedelta, timezone
from typing import Any

from ..database.db import Database, utc_now


def hash_password(password: str) -> str:
    """Hash a password with per-user random salt using stdlib ``hashlib.scrypt``."""
    salt = secrets.token_bytes(16)
    dk = hashlib.scrypt(password.encode("utf-8"), salt=salt, n=2**14, r=8, p=1)
    return f"scrypt${salt.hex()}${dk.hex()}"


def verify_password(password: str, stored_hash: str) -> bool:
    """Verify password against stored scrypt hash in constant time."""
    try:
        scheme, salt_hex, hash_hex = stored_hash.split("$", 2)
        if scheme != "scrypt":
            return False
        salt = bytes.fromhex(salt_hex)
        expected = bytes.fromhex(hash_hex)
        derived = hashlib.scrypt(password.encode("utf-8"), salt=salt, n=2**14, r=8, p=1)
        return hmac.compare_digest(derived, expected)
    except Exception:
        return False


def _token_hash(raw_token: str) -> str:
    return hashlib.sha256(raw_token.encode("utf-8")).hexdigest()


def create_user(
    db: Database,
    *,
    email: str,
    display_name: str,
    password: str,
    role: str = "user",
) -> dict[str, Any]:
    norm_email = email.strip().lower()
    if len(password) < 8:
        raise ValueError("Password must be at least 8 characters.")
    if "@" not in norm_email:
        raise ValueError("Valid email address required.")
    user_id = str(uuid.uuid4())
    pw_hash = hash_password(password)
    now = utc_now()
    db.execute(
        """
        INSERT INTO users (id, email, display_name, password_hash, role, created_at)
        VALUES (?, ?, ?, ?, ?, ?)
        """,
        (user_id, norm_email, display_name.strip() or norm_email.split("@")[0], pw_hash, role, now),
    )
    return {"id": user_id, "email": norm_email, "display_name": display_name.strip(), "role": role, "created_at": now}


def authenticate_user(db: Database, *, email: str, password: str) -> dict[str, Any] | None:
    row = db.fetch_one(
        "SELECT id, email, display_name, password_hash, role, created_at FROM users WHERE email = ?",
        (email.strip().lower(),),
    )
    if row is None or not verify_password(password, str(row["password_hash"])):
        return None
    return {k: v for k, v in row.items() if k != "password_hash"}


def create_session(db: Database, *, user_id: str, ttl_hours: int = 72) -> str:
    raw_token = secrets.token_urlsafe(32)
    expires = (datetime.now(tz=timezone.utc) + timedelta(hours=ttl_hours)).isoformat()
    db.execute(
        "INSERT INTO sessions (token_hash, user_id, expires_at, created_at) VALUES (?, ?, ?, ?)",
        (_token_hash(raw_token), user_id, expires, utc_now()),
    )
    return raw_token


def get_session_user(db: Database, raw_token: str | None) -> dict[str, Any] | None:
    if not raw_token:
        return None
    row = db.fetch_one(
        """
        SELECT u.id, u.email, u.display_name, u.role, s.expires_at
        FROM sessions s JOIN users u ON s.user_id = u.id
        WHERE s.token_hash = ?
        """,
        (_token_hash(raw_token),),
    )
    if row is None:
        return None
    try:
        exp = datetime.fromisoformat(str(row["expires_at"]))
        if exp < datetime.now(tz=timezone.utc):
            db.execute("DELETE FROM sessions WHERE token_hash = ?", (_token_hash(raw_token),))
            return None
    except ValueError:
        return None
    return {k: v for k, v in row.items() if k != "expires_at"}


def revoke_session(db: Database, raw_token: str | None) -> None:
    if raw_token:
        db.execute("DELETE FROM sessions WHERE token_hash = ?", (_token_hash(raw_token),))


def redact_secrets(text: str, secrets_to_hide: list[str | None]) -> str:
    """Scrub known secret values before logging or returning messages."""
    clean = text
    for s in secrets_to_hide:
        if s and len(s) >= 6 and s in clean:
            clean = clean.replace(s, "[REDACTED]")
    return clean
