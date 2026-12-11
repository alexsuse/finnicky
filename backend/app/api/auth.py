from datetime import datetime

from fastapi import APIRouter, Depends, HTTPException, Request, Response
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from app.auth.passwords import verify_password
from app.auth.security import (
    get_db,
    require_csrf,
    require_session,
    validate_host,
    validate_same_origin,
)
from app.auth.sessions import SESSION_COOKIE_NAME, create_session, revoke_session
from app.storage.models import AuthSession, OwnerCredential

router = APIRouter(prefix="/api/auth", tags=["auth"])


class LoginRequest(BaseModel):
    password: str = Field(min_length=1)


class SessionResponse(BaseModel):
    authenticated: bool
    csrf_token: str
    expires_at: datetime


class LogoutResponse(BaseModel):
    authenticated: bool


@router.post("/login", response_model=SessionResponse)
def login(
    payload: LoginRequest,
    request: Request,
    response: Response,
    db: Session = Depends(get_db),
):
    validate_host(request)
    validate_same_origin(request)

    client_key = request.client.host if request.client else "unknown"
    limiter = request.app.state.rate_limiter
    if limiter.is_limited(client_key):
        raise HTTPException(429, "Too many login attempts; try again later")

    credential = db.get(OwnerCredential, 1)
    if credential is None or not verify_password(credential.password_hash, payload.password):
        limiter.record_failure(client_key)
        raise HTTPException(401, "Invalid credentials")

    limiter.reset(client_key)
    raw_token, auth_session = create_session(db)
    response.set_cookie(
        key=SESSION_COOKIE_NAME,
        value=raw_token,
        httponly=True,
        samesite="lax",
        secure=request.url.scheme == "https",
        path="/",
        max_age=int((auth_session.expires_at - auth_session.created_at).total_seconds()),
    )
    return SessionResponse(
        authenticated=True,
        csrf_token=auth_session.csrf_token,
        expires_at=auth_session.expires_at,
    )


@router.get("/session", response_model=SessionResponse)
def session_info(auth_session: AuthSession = Depends(require_session)):
    return SessionResponse(
        authenticated=True,
        csrf_token=auth_session.csrf_token,
        expires_at=auth_session.expires_at,
    )


@router.post("/logout", response_model=LogoutResponse)
def logout(
    response: Response,
    db: Session = Depends(get_db),
    auth_session: AuthSession = Depends(require_csrf),
):
    revoke_session(db, auth_session)
    response.delete_cookie(key=SESSION_COOKIE_NAME, path="/")
    return LogoutResponse(authenticated=False)
