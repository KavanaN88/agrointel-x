"""Password hashing (Argon2id), JWT access tokens and opaque refresh tokens."""
import hashlib
import re
import secrets
import time
from datetime import datetime, timedelta, timezone
from typing import Optional

import jwt
from argon2 import PasswordHasher
from argon2.exceptions import InvalidHashError, VerificationError, VerifyMismatchError

from .config import settings

_ph = PasswordHasher()   # Argon2id with the library's recommended parameters


def hash_password(password: str) -> str:
    return _ph.hash(password)


def verify_password(password: str, password_hash: str) -> bool:
    try:
        return _ph.verify(password_hash, password)
    except (VerifyMismatchError, VerificationError, InvalidHashError):
        return False


def password_needs_rehash(password_hash: str) -> bool:
    try:
        return _ph.check_needs_rehash(password_hash)
    except InvalidHashError:
        return True


def password_problems(password: str) -> list[str]:
    """Returns the list of rules the password fails. Empty list means it is acceptable."""
    out = []
    if len(password) < 8:
        out.append("length")
    if not re.search(r"[A-Z]", password):
        out.append("upper")
    if not re.search(r"[a-z]", password):
        out.append("lower")
    if not re.search(r"\d", password):
        out.append("digit")
    if not re.search(r"[^A-Za-z0-9]", password):
        out.append("symbol")
    return out


def sha256(text: str) -> str:
    return hashlib.sha256(text.encode()).hexdigest()


def new_refresh_token() -> str:
    return secrets.token_urlsafe(48)


def create_access_token(user_id: str, role: str, session_id: str) -> str:
    now = datetime.now(timezone.utc)
    payload = {
        "sub": user_id, "role": role, "sid": session_id,
        "iat": int(now.timestamp()),
        "exp": int((now + timedelta(minutes=settings.access_token_minutes)).timestamp()),
        "typ": "access",
    }
    return jwt.encode(payload, settings.jwt_secret, algorithm=settings.jwt_algorithm)


def decode_access_token(token: str) -> Optional[dict]:
    try:
        data = jwt.decode(token, settings.jwt_secret, algorithms=[settings.jwt_algorithm])
    except jwt.PyJWTError:
        return None
    return data if data.get("typ") == "access" else None


# --- simple in-memory login throttle (per email). Use Redis if you run several workers. ---
_failures: dict[str, list[float]] = {}


def login_locked(email: str) -> bool:
    now = time.time()
    window = settings.login_lock_minutes * 60
    hits = [t for t in _failures.get(email.lower(), []) if now - t < window]
    _failures[email.lower()] = hits
    return len(hits) >= settings.login_max_failures


def record_login_failure(email: str) -> None:
    _failures.setdefault(email.lower(), []).append(time.time())


def clear_login_failures(email: str) -> None:
    _failures.pop(email.lower(), None)
