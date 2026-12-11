import hmac
from collections.abc import Generator
from os import getenv
from urllib.parse import urlparse

from fastapi import Depends, HTTPException, Request
from sqlalchemy.orm import Session

from app.auth.sessions import SESSION_COOKIE_NAME, get_valid_session
from app.storage.models import AuthSession

ALLOWED_HOSTS = {"localhost", "127.0.0.1", "[::1]", "testserver"}


def _extract_host(host_header: str) -> str:
    value = host_header.strip().lower()
    if value.startswith("["):
        end = value.find("]")
        return value[: end + 1] if end != -1 else value
    return value.split(":", 1)[0]


def validate_host(request: Request) -> None:
    """Reject requests with unexpected Host headers."""
    host_header = request.headers.get("host")
    private_host = getenv("FINNICKY_PRIVATE_HOST", "").strip().lower()
    host = _extract_host(host_header or "")
    if not host or (host not in ALLOWED_HOSTS and host != private_host):
        raise HTTPException(400, "Invalid Host header")


def validate_same_origin(request: Request) -> None:
    """Validate Origin or Referer against Host for state-changing requests."""
    host_header = request.headers.get("host")
    if not host_header:
        raise HTTPException(400, "Missing Host header")
    expected_origin = f"{request.url.scheme}://{host_header.lower()}"

    origin = request.headers.get("origin")
    if origin is not None:
        parsed = urlparse(origin)
        if f"{parsed.scheme}://{parsed.netloc.lower()}" != expected_origin:
            raise HTTPException(403, "Cross-origin request rejected")
        return

    referer = request.headers.get("referer")
    if referer is not None:
        parsed = urlparse(referer)
        if f"{parsed.scheme}://{parsed.netloc.lower()}" != expected_origin:
            raise HTTPException(403, "Cross-origin referer rejected")


def get_db(request: Request) -> Generator[Session, None, None]:
    with Session(request.app.state.database) as session:
        yield session


def require_session(
    request: Request,
    db: Session = Depends(get_db),
) -> AuthSession:
    """Require an active, unrevoked, unexpired server-side session."""
    validate_host(request)
    raw_token = request.cookies.get(SESSION_COOKIE_NAME)
    auth_session = get_valid_session(db, raw_token)
    if auth_session is None:
        raise HTTPException(401, "Authentication required")
    return auth_session


def require_csrf(
    request: Request,
    auth_session: AuthSession = Depends(require_session),
) -> AuthSession:
    """Require same-origin and a valid X-CSRF-Token header for state-changing routes."""
    validate_same_origin(request)
    csrf_header = request.headers.get("x-csrf-token")
    if not csrf_header or not hmac.compare_digest(csrf_header, auth_session.csrf_token):
        raise HTTPException(403, "Invalid or missing CSRF token")
    return auth_session
