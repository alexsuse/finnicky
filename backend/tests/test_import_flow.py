from pathlib import Path

from alembic import command
from alembic.config import Config
from fastapi.testclient import TestClient
from reportlab.pdfgen.canvas import Canvas
from sqlalchemy.orm import Session

from app.auth.cli import set_owner_password
from app.main import create_app
from app.storage.database import make_engine


def test_synthetic_import_edit_and_archive(tmp_path):
    engine = make_engine(tmp_path / "test.sqlite3")
    config = Config("alembic.ini")
    config.attributes["engine"] = engine
    command.upgrade(config, "head")
    password = "synthetic-test-password"
    with Session(engine) as db:
        set_owner_password(db, password)
    inbox = tmp_path / "inbox"
    inbox.mkdir()
    fixture = Path(__file__).parent / "fixtures" / "synthetic" / "layout-exercise.pdf"
    payload = fixture.read_bytes()
    (inbox / "A-synthetic.pdf").write_bytes(payload)
    (inbox / "B-synthetic-duplicate.pdf").write_bytes(payload)
    (inbox / "C-synthetic-revision.pdf").write_bytes(payload + b"\n")
    (inbox / "D-synthetic-malformed.pdf").write_bytes(b"%PDF-1.7\n")
    unsupported = inbox / "E-synthetic-unsupported.pdf"
    pdf = Canvas(str(unsupported))
    pdf.drawString(36, 750, "SYNTHETIC TEST DATA - Unsupported layout")
    pdf.save()

    with TestClient(
        create_app(engine, import_config=(inbox, tmp_path / "archive", "synthetic-account"))
    ) as client:
        assert client.post("/api/import-runs").status_code == 401
        assert client.get("/api/import-runs/unknown").status_code == 401
        assert client.get("/api/source-documents/review").status_code == 401
        assert client.get("/api/source-documents/unknown/download").status_code == 401
        session = client.post("/api/auth/login", json={"password": password}).json()
        headers = {"X-CSRF-Token": session["csrf_token"]}
        assert client.post("/api/import-runs").status_code == 403
        run = client.post("/api/import-runs", headers=headers)
        assert run.status_code == 202
        files = client.get(f"/api/import-runs/{run.json()['id']}").json()["files"]
        assert [row["status"] for row in files] == [
            "accepted",
            "duplicate",
            "needs_review",
            "failed",
            "failed",
        ]
        assert files[2]["warnings"][0]["code"] == "duplicate_statement_key"
        (inbox / "C-synthetic-revision.pdf").unlink()
        queue = client.get("/api/source-documents/review").json()
        assert [row["filename"] for row in queue] == ["C-synthetic-revision.pdf"]
        download = f"/api/source-documents/{files[0]['source_document_id']}/download"
        assert client.get(download).content == payload
        failed_document = files[4]["source_document_id"]
        assert failed_document is not None
        failed_download = client.get(f"/api/source-documents/{failed_document}/download")
        assert failed_download.content == unsupported.read_bytes()
        month = client.get("/api/months/2026-12").json()
        assert month["statement_count"] == 1
        assert month["spending_centavos"] == 41200
        assert month["statement_amount_due_centavos"] == 43200
        assert len(month["transactions"]) == 8
        assert {card["label"]: card["amount_centavos"] for card in month["cards"]} == {
            "Final 1001 · Ana Exemplo": 20000,
            "Final 2002 · Bruno Exemplo": 20700,
            "Sem cartão": 500,
        }
        assert month["transactions"][0]["card_printed_holder"] == "Ana Exemplo"
        assert month["transactions"][0]["cardholder_id"] is None
        card_id = month["transactions"][0]["card_id"]
        assert card_id
        sliced = client.get("/api/months/2026-12", params={"card_id": card_id}).json()
        assert sliced["spending_centavos"] == 20000
        assert sliced["statement_amount_due_centavos"] == 43200
        assigned = client.patch(
            f"/api/cards/{card_id}/cardholder",
            json={"holder_id": None, "printed_holder_card_id": card_id},
            headers=headers,
        )
        assert assigned.status_code == 200
        assert assigned.json()["cardholder"] == "Ana Exemplo"
        assert client.get("/api/cardholders").json()["cardholders"] == [
            {"id": assigned.json()["holder_id"], "display_name": "Ana Exemplo"}
        ]
        row = month["transactions"][0]
        category = client.post("/api/categories", json={"name": "Synthetic"}, headers=headers)
        category_id = category.json()["id"]
        edit = f"/api/transactions/{row['id']}/category"
        assert client.patch(edit, json={"category_id": category_id}, headers=headers).is_success
        assert client.post("/api/import-runs", headers=headers).status_code == 202
        updated = client.get("/api/months/2026-12").json()
        assert updated["transactions"][0]["category_id"] == category_id
        assert updated["spending_centavos"] == 41200
        assert client.post("/api/auth/logout", headers=headers).is_success
        assert client.get(download).status_code == 401
    engine.dispose()
