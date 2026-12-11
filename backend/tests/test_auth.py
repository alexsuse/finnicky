from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest
from alembic import command
from alembic.config import Config
from fastapi.testclient import TestClient
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.auth.cli import set_owner_password
from app.auth.sessions import SESSION_COOKIE_NAME, hash_token
from app.main import create_app
from app.seed_demo import seed
from app.storage.database import make_engine
from app.storage.models import AuthSession, OwnerCredential

TEST_PASSPHRASE = "synthetic-owner-passphrase-2026"


@pytest.fixture
def auth_db(tmp_path):
    engine = make_engine(tmp_path / "auth_test.sqlite3")
    config = Config(str(Path(__file__).parents[1] / "alembic.ini"))
    config.attributes["engine"] = engine
    command.upgrade(config, "head")
    seed(engine)
    with Session(engine) as db:
        set_owner_password(db, TEST_PASSPHRASE)
    yield engine
    engine.dispose()


def test_owner_password_setup_and_hash_storage(auth_db):
    with Session(auth_db) as db:
        cred = db.get(OwnerCredential, 1)
        assert cred is not None
        assert cred.password_hash.startswith("$argon2id$")
        assert TEST_PASSPHRASE not in cred.password_hash

        with pytest.raises(ValueError, match="at least 12"):
            set_owner_password(db, "short")


def test_login_session_and_logout_lifecycle(auth_db):
    client = TestClient(create_app(auth_db))

    # Wrong password -> 401
    bad = client.post("/api/auth/login", json={"password": "wrong-passphrase-123"})
    assert bad.status_code == 401

    # Valid login -> 200, HttpOnly SameSite=lax cookie, hashed token in DB
    login = client.post("/api/auth/login", json={"password": TEST_PASSPHRASE})
    assert login.status_code == 200
    body = login.json()
    assert body["authenticated"] is True
    assert body["csrf_token"]
    raw_cookie = login.cookies.get(SESSION_COOKIE_NAME)
    assert raw_cookie

    set_cookie_header = login.headers.get("set-cookie", "").lower()
    assert "httponly" in set_cookie_header
    assert "samesite=lax" in set_cookie_header

    with Session(auth_db) as db:
        row = db.scalar(select(AuthSession))
        assert row is not None
        assert row.token_hash == hash_token(raw_cookie)
        assert row.token_hash != raw_cookie
        assert row.revoked_at is None

    # Session endpoint returns current session info
    sess = client.get("/api/auth/session")
    assert sess.status_code == 200
    assert sess.json()["csrf_token"] == body["csrf_token"]

    # Financial endpoint works when authenticated
    assert client.get("/api/months").status_code == 200

    # Logout without CSRF token -> 403
    no_csrf = client.post("/api/auth/logout")
    assert no_csrf.status_code == 403

    # Logout with wrong CSRF token -> 403
    bad_csrf = client.post("/api/auth/logout", headers={"X-CSRF-Token": "wrong"})
    assert bad_csrf.status_code == 403

    # Logout with valid CSRF token -> 200, revokes session
    logout = client.post("/api/auth/logout", headers={"X-CSRF-Token": body["csrf_token"]})
    assert logout.status_code == 200
    assert logout.json() == {"authenticated": False}

    # Subsequent access denied -> 401
    assert client.get("/api/auth/session").status_code == 401
    assert client.get("/api/months").status_code == 401


def test_expired_session_rejected(auth_db):
    client = TestClient(create_app(auth_db))
    login = client.post("/api/auth/login", json={"password": TEST_PASSPHRASE})
    assert login.status_code == 200

    with Session(auth_db) as db:
        row = db.scalar(select(AuthSession))
        assert row is not None
        row.expires_at = datetime.now(UTC) - timedelta(minutes=1)
        db.commit()

    assert client.get("/api/auth/session").status_code == 401
    assert client.get("/api/months").status_code == 401


def test_login_rate_limiting_ignores_forwarded_headers(auth_db):
    client = TestClient(create_app(auth_db))
    for i in range(5):
        resp = client.post(
            "/api/auth/login",
            json={"password": "wrong-passphrase"},
            headers={"X-Forwarded-For": f"10.0.0.{i + 1}"},
        )
        assert resp.status_code == 401

    throttled = client.post(
        "/api/auth/login",
        json={"password": TEST_PASSPHRASE},
        headers={"X-Forwarded-For": "10.0.0.99"},
    )
    assert throttled.status_code == 429


def test_csrf_origin_and_host_defense(auth_db):
    client = TestClient(create_app(auth_db))

    # Cross-origin login rejected
    cross_login = client.post(
        "/api/auth/login",
        json={"password": TEST_PASSPHRASE},
        headers={"Origin": "https://evil.example"},
    )
    assert cross_login.status_code == 403

    # Cross-origin referer login rejected
    cross_ref = client.post(
        "/api/auth/login",
        json={"password": TEST_PASSPHRASE},
        headers={"Referer": "https://evil.example/attack"},
    )
    assert cross_ref.status_code == 403

    # Invalid Host header rejected
    bad_host = client.get("/api/auth/session", headers={"Host": "evil.example"})
    assert bad_host.status_code == 400


@pytest.mark.parametrize(
    "method,path",
    [
        ("GET", "/api/months"),
        ("GET", "/api/months/2026-12"),
        ("GET", "/api/auth/session"),
        ("POST", "/api/auth/logout"),
    ],
)
def test_adversarial_unauthenticated_access_denied(auth_db, method, path):
    client = TestClient(create_app(auth_db))
    resp = client.request(method, path)
    assert resp.status_code == 401


def test_health_remains_public(auth_db):
    client = TestClient(create_app(auth_db))
    resp = client.get("/api/health")
    assert resp.status_code == 200
    assert resp.json()["status"] == "ok"
