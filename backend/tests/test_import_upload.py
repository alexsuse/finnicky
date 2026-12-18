"""Browser upload imports (ING-03), exercised only with synthetic PDFs."""

import io
from pathlib import Path
from urllib.parse import quote

import pytest
from alembic import command
from alembic.config import Config
from fastapi.testclient import TestClient
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.api import imports as imports_api
from app.auth.cli import set_owner_password
from app.main import create_app
from app.storage.database import make_engine
from app.storage.models import ImportRun, ImportRunFile, SourceDocument

PASSWORD = "synthetic-upload-test-password"
FIXTURE = Path(__file__).parent / "fixtures" / "synthetic" / "layout-exercise.pdf"
IMPORT_ENV = ("FINNICKY_INBOX", "FINNICKY_ARCHIVE", "FINNICKY_IMPORT_ACCOUNT", "FINNICKY_DATABASE")


@pytest.fixture(autouse=True)
def clean_import_env(monkeypatch):
    for name in IMPORT_ENV:
        monkeypatch.delenv(name, raising=False)


@pytest.fixture
def engine(tmp_path):
    engine = make_engine(tmp_path / "upload.sqlite3")
    config = Config(str(Path(__file__).parents[1] / "alembic.ini"))
    config.attributes["engine"] = engine
    command.upgrade(config, "head")
    with Session(engine) as db:
        set_owner_password(db, PASSWORD)
    yield engine
    engine.dispose()


def _client(engine, import_config):
    client = TestClient(create_app(engine, import_config=import_config))
    token = client.post("/api/auth/login", json={"password": PASSWORD}).json()["csrf_token"]
    return client, {"X-CSRF-Token": token}


def _upload(client, headers, data, filename="synthetic-upload.pdf", content_type="application/pdf"):
    return client.post(
        "/api/import-uploads",
        content=data,
        headers={
            **headers,
            "Content-Type": content_type,
            "X-Upload-Filename": quote(filename, safe=""),
        },
    )


@pytest.fixture
def inboxless(engine, tmp_path):
    client, headers = _client(engine, (None, tmp_path / "archive", "synthetic-account"))
    with client:
        yield client, headers


def test_upload_accepts_then_flags_duplicate_and_downloads_original(engine, inboxless):
    client, headers = inboxless
    payload = FIXTURE.read_bytes()
    first = _upload(client, headers, payload, filename="Fatura sintética.pdf")
    assert first.status_code == 200
    body = first.json()
    assert body["status"] == "completed"
    assert body["finished_at"] is not None
    [accepted] = body["files"]
    assert accepted["filename"] == "Fatura sintética.pdf"
    assert accepted["status"] == "accepted"
    assert accepted["report_month"] == "2026-12"
    assert client.get(f"/api/import-runs/{body['id']}").json() == body

    second = _upload(client, headers, payload).json()
    assert [row["status"] for row in second["files"]] == ["duplicate"]
    assert second["files"][0]["source_document_id"] == accepted["source_document_id"]

    download = client.get(f"/api/source-documents/{accepted['source_document_id']}/download")
    assert download.status_code == 200
    assert download.content == payload
    month = client.get("/api/months/2026-12").json()
    assert month["statement_count"] == 1
    assert month["spending_centavos"] == 41200


def test_inboxless_config_offers_upload_but_not_folder_scan(inboxless):
    client, headers = inboxless
    config = client.get("/api/import-config").json()
    assert config["folder_scan"] is False
    assert config["upload"] is True
    assert config["max_file_bytes"] == imports_api.DEFAULT_MAX_PDF_BYTES
    assert client.post("/api/import-runs", headers=headers).status_code == 409


def test_config_with_inbox_offers_both(engine, tmp_path):
    inbox = tmp_path / "inbox"
    inbox.mkdir()
    client, _ = _client(engine, (inbox, tmp_path / "archive", "synthetic-account"))
    with client:
        config = client.get("/api/import-config").json()
    assert (config["folder_scan"], config["upload"]) == (True, True)


def test_demo_mode_rejects_upload(engine):
    client, headers = _client(engine, None)
    with client:
        config = client.get("/api/import-config").json()
        assert (config["folder_scan"], config["upload"]) == (False, False)
        assert _upload(client, headers, FIXTURE.read_bytes()).status_code == 409


def test_non_pdf_bytes_fail_with_invalid_header(inboxless):
    client, headers = inboxless
    response = _upload(client, headers, b"SYNTHETIC not a pdf")
    assert response.status_code == 200
    [row] = response.json()["files"]
    assert row["status"] == "failed"
    assert row["warnings"][0]["code"] == "invalid_pdf_header"


@pytest.mark.parametrize("content_type", ["application/octet-stream", "text/plain", ""])
def test_wrong_content_type_is_415(inboxless, content_type):
    client, headers = inboxless
    response = _upload(client, headers, FIXTURE.read_bytes(), content_type=content_type)
    assert response.status_code == 415


def test_content_type_parameters_are_accepted(inboxless):
    client, headers = inboxless
    response = _upload(
        client, headers, FIXTURE.read_bytes(), content_type="Application/PDF; charset=binary"
    )
    assert response.status_code == 200


def test_oversized_declared_and_streamed_bodies_are_413(engine, inboxless, monkeypatch):
    client, headers = inboxless
    monkeypatch.setattr(imports_api, "DEFAULT_MAX_PDF_BYTES", 64)
    declared = _upload(client, headers, b"%PDF-" + b"0" * 100)
    assert declared.status_code == 413

    def chunks():
        for _ in range(10):
            yield b"%PDF-" + b"0" * 20

    streamed = client.post(
        "/api/import-uploads",
        content=chunks(),
        headers={**headers, "Content-Type": "application/pdf", "X-Upload-Filename": "big.pdf"},
    )
    assert streamed.status_code == 413
    with Session(engine) as db:
        assert db.scalars(select(ImportRun)).first() is None
        assert db.scalars(select(SourceDocument)).first() is None


def test_upload_requires_session_and_csrf(engine, tmp_path):
    config = (None, tmp_path / "archive", "synthetic-account")
    with TestClient(create_app(engine, import_config=config)) as anonymous:
        assert _upload(anonymous, {}, FIXTURE.read_bytes()).status_code == 401
    client, _ = _client(engine, config)
    with client:
        assert _upload(client, {}, FIXTURE.read_bytes()).status_code == 403
        assert _upload(client, {"X-CSRF-Token": "wrong"}, FIXTURE.read_bytes()).status_code == 403
    with Session(engine) as db:
        assert db.scalars(select(ImportRun)).first() is None


def test_upload_is_serialized_with_scans(engine, inboxless):
    client, headers = inboxless
    lock = client.app.state.scan_lock
    assert lock.acquire(blocking=False)
    try:
        assert _upload(client, headers, FIXTURE.read_bytes()).status_code == 409
    finally:
        lock.release()
    assert _upload(client, headers, FIXTURE.read_bytes()).status_code == 200
    assert lock.acquire(blocking=False)
    lock.release()


@pytest.mark.parametrize(
    ("raw", "expected"),
    [
        ("../../x\u0000.pdf", "x.pdf"),
        ("..\\..\\windows\\y.pdf", "y.pdf"),
        ("a‮b\nc.pdf", "abc.pdf"),
        ("..", "fatura.pdf"),
        ("", "fatura.pdf"),
        ("x" * 300 + ".pdf", "x" * 251 + ".pdf"),
    ],
)
def test_sanitize_upload_filename(raw, expected):
    assert imports_api.sanitize_upload_filename(quote(raw, safe="")) == expected


def test_invalid_utf8_filename_falls_back():
    assert imports_api.sanitize_upload_filename("%FF%FE.pdf") == "fatura.pdf"
    assert imports_api.sanitize_upload_filename(None) == "fatura.pdf"


def test_traversal_filename_is_stored_sanitized(engine, inboxless, tmp_path):
    client, headers = inboxless
    response = _upload(client, headers, FIXTURE.read_bytes(), filename="../../x\u0000.pdf")
    [row] = response.json()["files"]
    assert row["filename"] == "x.pdf"
    with Session(engine) as db:
        assert db.scalars(select(ImportRunFile.filename)).one() == "x.pdf"
        assert db.scalars(select(SourceDocument.original_filename)).one() == "x.pdf"
    assert not (tmp_path.parent / "x.pdf").exists()
    assert not (tmp_path / "x.pdf").exists()
    download = client.get(f"/api/source-documents/{row['source_document_id']}/download")
    assert download.content == FIXTURE.read_bytes()


def test_unexpected_failure_marks_run_failed_without_details(engine, inboxless, monkeypatch):
    client, headers = inboxless

    def explode(*args, **kwargs):
        raise ValueError("synthetic secret detail")

    monkeypatch.setattr(imports_api, "import_document_bytes", explode)
    response = _upload(client, headers, FIXTURE.read_bytes())
    assert response.status_code == 200
    assert response.json()["status"] == "failed"
    assert "synthetic secret detail" not in response.text
    assert client.app.state.scan_lock.acquire(blocking=False)
    client.app.state.scan_lock.release()


def test_environment_import_mode_without_inbox(engine, tmp_path, monkeypatch):
    monkeypatch.setenv("FINNICKY_DATABASE", str(tmp_path / "upload.sqlite3"))
    monkeypatch.setenv("FINNICKY_ARCHIVE", str(tmp_path / "archive"))
    monkeypatch.setenv("FINNICKY_IMPORT_ACCOUNT", "synthetic-account")
    app = create_app(engine)
    assert app.state.import_config.inbox is None
    assert app.state.import_config.archive == tmp_path / "archive"

    monkeypatch.setenv("FINNICKY_INBOX", str(tmp_path / "archive"))
    with pytest.raises(RuntimeError, match="separate"):
        create_app(engine)
    monkeypatch.setenv("FINNICKY_INBOX", str(tmp_path / "inbox"))
    assert create_app(engine).state.import_config.inbox == tmp_path / "inbox"

    monkeypatch.delenv("FINNICKY_ARCHIVE")
    with pytest.raises(RuntimeError, match="together"):
        create_app(engine)


def test_image_only_pdf_fails_with_no_text_layer_and_text_pdf_with_parse_error(inboxless):
    from reportlab.pdfgen.canvas import Canvas

    client, headers = inboxless

    def synthetic_pdf(draw) -> bytes:
        buffer = io.BytesIO()
        pdf = Canvas(buffer)
        draw(pdf)
        pdf.save()
        return buffer.getvalue()

    image_only = synthetic_pdf(lambda pdf: pdf.rect(72, 600, 300, 120, fill=1))
    unsupported = synthetic_pdf(
        lambda pdf: pdf.drawString(36, 750, "SYNTHETIC TEST DATA - Unsupported layout")
    )

    for payload, code in ((image_only, "no_text_layer"), (unsupported, "parse_error")):
        [row] = _upload(client, headers, payload).json()["files"]
        assert row["status"] == "failed"
        assert [w["code"] for w in row["warnings"]] == [code]
        [again] = _upload(client, headers, payload).json()["files"]
        assert again["status"] == "failed"
