"""FND-03 groundwork: content-based dispatch, OFX routing, bank route guards, constraints.

Synthetic data only.
"""

from pathlib import Path
from urllib.parse import quote

import pytest
from alembic import command
from alembic.config import Config
from fastapi.testclient import TestClient
from sqlalchemy import text
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.auth.cli import set_owner_password
from app.imports import service
from app.imports.ofx import service as ofx_service
from app.main import create_app
from app.storage.database import make_engine

FIXTURES = Path(__file__).parent / "fixtures" / "synthetic"
PDF = (FIXTURES / "layout-exercise.pdf").read_bytes()
OFX = (FIXTURES / "synthetic-bank-statement.ofx").read_bytes()
PASSWORD = "synthetic-fnd03-test-password"


@pytest.fixture
def engine(tmp_path):
    engine = make_engine(tmp_path / "fnd03.sqlite3")
    config = Config("alembic.ini")
    config.attributes["engine"] = engine
    command.upgrade(config, "head")
    with Session(engine) as db:
        set_owner_password(db, PASSWORD)
    yield engine
    engine.dispose()


@pytest.fixture
def recorded_ofx(monkeypatch):
    calls = []

    def fake_import_ofx_bytes(engine, *, run_id, filename, data, archive_dir):
        calls.append((filename, data))
        with Session(engine) as session, session.begin():
            service._record_failed_run_file(
                session, run_id=run_id, filename=filename, code="synthetic", message="x"
            )

    monkeypatch.setattr(ofx_service, "import_ofx_bytes", fake_import_ofx_bytes)
    return calls


def test_detect_document_kind_uses_content_not_names() -> None:
    assert service.detect_document_kind(PDF) == "pdf"
    assert service.detect_document_kind(OFX) == "ofx"
    assert service.detect_document_kind(b"\xef\xbb\xbf\r\n" + OFX) == "ofx"
    xml = b'<?xml version="1.0"?>\n<?OFX OFXHEADER="200" VERSION="220"?>\n<OFX></OFX>'
    assert service.detect_document_kind(xml) == "ofx"
    assert service.detect_document_kind(b"<OFX>no header</OFX>") is None
    assert service.detect_document_kind(b"not a statement") is None


def test_upload_routes_ofx_content_to_the_ofx_importer(engine, tmp_path, recorded_ofx):
    app = create_app(engine, import_config=(None, tmp_path / "archive", "synthetic"))
    with TestClient(app) as client:
        csrf = client.post("/api/auth/login", json={"password": PASSWORD}).json()["csrf_token"]
        response = client.post(
            "/api/import-uploads",
            content=OFX,
            headers={
                "X-CSRF-Token": csrf,
                "Content-Type": "application/x-ofx",
                "X-Upload-Filename": quote("extrato sintético.ofx"),
            },
        )
        assert response.status_code == 200
        assert recorded_ofx == [("extrato sintético.ofx", OFX)]
        # A PDF labelled as OFX is still imported by content.
        pdf = client.post(
            "/api/import-uploads",
            content=PDF,
            headers={"X-CSRF-Token": csrf, "Content-Type": "application/x-ofx",
                     "X-Upload-Filename": "fatura.pdf"},
        ).json()
        assert pdf["files"][0]["status"] == "accepted"
        assert pdf["files"][0]["document_kind"] == "card_bill"
        assert pdf["files"][0]["report_months"] == ["2026-12"]
        assert len(recorded_ofx) == 1


def test_folder_scan_includes_ofx_files(engine, tmp_path, recorded_ofx):
    inbox = tmp_path / "inbox"
    inbox.mkdir()
    (inbox / "extrato.ofx").write_bytes(OFX)
    (inbox / "notes.txt").write_text("ignored", encoding="utf-8")
    service.run_inbox_scan(engine, inbox_dir=inbox, archive_dir=tmp_path / "archive")
    assert [name for name, _ in recorded_ofx] == ["extrato.ofx"]


def test_bank_routes_require_session_and_csrf(engine, tmp_path):
    app = create_app(engine, import_config=(None, tmp_path / "archive", "synthetic"))
    with TestClient(app) as client:
        for path in ("/api/bank/months/2026-12", "/api/overview/2026-12",
                     "/api/categorization/merchants"):
            assert client.get(path).status_code == 401
        client.post("/api/auth/login", json={"password": PASSWORD})
        body = {"merchant_key": "sintetico", "treatment": "transfer"}
        assert client.post("/api/merchant-classifications", json=body).status_code == 403
        assert client.get("/api/bank/months/2026-13").status_code == 422


def test_card_payment_rows_must_be_debits(engine) -> None:
    with engine.begin() as db:
        db.execute(text("INSERT INTO categories (id, name) VALUES ('unassigned', 'Sem categoria')"))
        db.execute(text(
            "INSERT INTO bank_accounts VALUES ('ba', 'itau', '0341', '0000999990', '9990', 'x')"
        ))
        db.execute(text(
            "INSERT INTO import_runs (id, started_at, status) VALUES ('r', '2026-12-01', 'running')"
        ))
        db.execute(text(
            "INSERT INTO source_documents (id, run_id, sha256, archive_key, original_filename, "
            "file_size_bytes, adapter_version, status, warnings_json, created_at) VALUES "
            "('d', 'r', :sha, :key, 'x.ofx', 1, 'v', 'accepted', '[]', '2026-12-01')"
        ), {"sha": "0" * 64, "key": "0" * 64 + ".ofx"})
        db.execute(text(
            "INSERT INTO bank_statements VALUES ('bs', 'ba', 'd', '20261101', '20261231', "
            "'2026-11-01', '2026-12-31', NULL, NULL, 'accepted', 0, 0)"
        ))
    insert = text(
        "INSERT INTO bank_transactions (id, bank_account_id, bank_statement_id, fitid, trntype, "
        "raw_posted, posted_date, month, amount_centavos, memo, merchant_key, category_id, "
        "treatment) VALUES (:id, 'ba', 'bs', :id, 'CREDIT', '20261204', '2026-12-04', "
        "'2026-12', :amount, 'SINTETICO', 'sintetico', 'unassigned', :treatment)"
    )
    with engine.begin() as db:
        db.execute(insert, {"id": "ok", "amount": -100, "treatment": "card_payment"})
    with pytest.raises(IntegrityError), engine.begin() as db:
        db.execute(insert, {"id": "bad", "amount": 100, "treatment": "card_payment"})
    with pytest.raises(IntegrityError), engine.begin() as db:
        db.execute(insert, {"id": "bad2", "amount": -1, "treatment": "savings"})
