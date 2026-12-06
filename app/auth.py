"""
Passwords and login sessions.

Sessions are random, unguessable tokens. The browser keeps the token in an HttpOnly cookie; the
server stores only its SHA-256 hash (``user_sessions`` table), so a leaked database can't be
replayed as a cookie. Logging out deletes the row, which really ends the session.
"""

import hashlib
import hmac
import os
import secrets
from base64 import b64decode, b64encode
from datetime import datetime, timedelta
from typing import Optional

from fastapi import Request
from sqlalchemy.orm import Session

from .models import User, UserSession

SESSION_COOKIE = "webable_session"
SESSION_TTL = timedelta(days=30)
# Refresh last_seen_at at most this often, to avoid a DB write on every request.
_TOUCH_EVERY = timedelta(minutes=10)

MIN_PASSWORD_LENGTH = 8

# Default passwords that old versions hard-coded for seeded accounts. They are public (they were in
# the repository), so any account still using one is forced to pick a new password at next login.
PUBLICLY_KNOWN_PASSWORDS = ("ChangeMe_vvazzs!", "ChangeMe_insane!")


def uses_public_password(encoded: str) -> bool:
    return any(verify_password(p, encoded) for p in PUBLICLY_KNOWN_PASSWORDS)


def hash_password(password: str) -> str:
    salt = os.urandom(16)
    digest = hashlib.pbkdf2_hmac("sha256", password.encode("utf-8"), salt, 120_000)
    return f"{b64encode(salt).decode()}${b64encode(digest).decode()}"


def verify_password(password: str, encoded: str) -> bool:
    try:
        salt_b64, digest_b64 = encoded.split("$", 1)
        salt = b64decode(salt_b64.encode())
        expected = b64decode(digest_b64.encode())
    except ValueError:
        return False
    got = hashlib.pbkdf2_hmac("sha256", password.encode("utf-8"), salt, 120_000)
    return hmac.compare_digest(got, expected)


def _token_hash(token: str) -> str:
    return hashlib.sha256(token.encode("utf-8")).hexdigest()


def issue_session(db: Session, user: User) -> str:
    """Create a server-side session for ``user`` and return the cookie value."""
    token = secrets.token_urlsafe(32)
    now = datetime.utcnow()
    db.add(
        UserSession(
            token_hash=_token_hash(token),
            user_id=user.id,
            created_at=now,
            last_seen_at=now,
            expires_at=now + SESSION_TTL,
        )
    )
    db.commit()
    return token


def revoke_session(db: Session, token: str | None) -> None:
    if not token:
        return
    db.query(UserSession).filter(UserSession.token_hash == _token_hash(token)).delete(synchronize_session=False)
    db.commit()


def revoke_all_sessions(db: Session, user_id: int) -> None:
    db.query(UserSession).filter(UserSession.user_id == user_id).delete(synchronize_session=False)
    db.commit()


def set_session_cookie(resp, token: str) -> None:
    resp.set_cookie(
        SESSION_COOKIE,
        token,
        max_age=int(SESSION_TTL.total_seconds()),
        httponly=True,
        samesite="lax",
    )


def current_user(request: Request, db: Session) -> Optional[User]:
    token = request.cookies.get(SESSION_COOKIE)
    if not token or len(token) > 200:
        return None
    sess = db.query(UserSession).filter(UserSession.token_hash == _token_hash(token)).first()
    if not sess:
        return None
    now = datetime.utcnow()
    if sess.expires_at <= now:
        db.delete(sess)
        db.commit()
        return None
    if now - sess.last_seen_at >= _TOUCH_EVERY:
        sess.last_seen_at = now
        db.commit()
    return db.query(User).filter(User.id == sess.user_id).first()
