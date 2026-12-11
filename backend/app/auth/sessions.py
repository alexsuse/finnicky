import hashlib
import secrets
from datetime import UTC, datetime, timedelta
from uuid import uuid4

from sqlalchemy import select, update
from sqlalchemy.orm import Session

from app.storage.models import AuthSession

SESSION_COOKIE_NAME = "finnicky_session"
DEFAULT_SESSION_TTL = timedelta(hours=12)


def _utc_now(now: datetime | None = None) -> datetime:
    if now is None:
        return datetime.now(UTC)
    if now.tzinfo is None:
        return now.replace(tzinfo=UTC)
    return now.astimezone(UTC)


def _as_utc(value: datetime) -> datetime:
    if value.tzinfo is None:
        return value.replace(tzinfo=UTC)
    return value.astimezone(UTC)


def hash_token(raw_token: str) -> str:
    """Return the SHA-256 hex digest of an opaque session token."""
    return hashlib.sha256(raw_token.encode("utf-8")).hexdigest()


def create_session(
    db: Session,
    ttl: timedelta = DEFAULT_SESSION_TTL,
    now: datetime | None = None,
) -> tuple[str, AuthSession]:
    """Create a server-managed session and return (raw_token, AuthSession)."""
    current = _utc_now(now)
    raw_token = secrets.token_urlsafe(32)
    csrf_token = secrets.token_urlsafe(32)
    row = AuthSession(
        id=str(uuid4()),
        token_hash=hash_token(raw_token),
        csrf_token=csrf_token,
        created_at=current,
        expires_at=current + ttl,
        revoked_at=None,
    )
    db.add(row)
    db.commit()
    db.refresh(row)
    return raw_token, row


def get_valid_session(
    db: Session,
    raw_token: str | None,
    now: datetime | None = None,
) -> AuthSession | None:
    """Look up an active, unrevoked, unexpired session by raw token."""
    if not raw_token:
        return None
    current = _utc_now(now)
    digest = hash_token(raw_token)
    row = db.scalar(select(AuthSession).where(AuthSession.token_hash == digest))
    if row is None or row.revoked_at is not None:
        return None
    if _as_utc(row.expires_at) <= current:
        return None
    return row


def revoke_session(db: Session, row: AuthSession, now: datetime | None = None) -> None:
    """Mark a session as revoked."""
    row.revoked_at = _utc_now(now)
    db.commit()


def revoke_all_sessions(db: Session, now: datetime | None = None) -> None:
    """Revoke all active sessions (e.g. on credential rotation)."""
    current = _utc_now(now)
    db.execute(
        update(AuthSession)
        .where(AuthSession.revoked_at.is_(None))
        .values(revoked_at=current)
    )
    db.commit()
