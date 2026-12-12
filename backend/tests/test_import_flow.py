from datetime import UTC, datetime
from pathlib import Path

import pytest
from alembic import command
from alembic.config import Config
from fastapi.testclient import TestClient
from reportlab.pdfgen.canvas import Canvas
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.auth.cli import set_owner_password
from app.finance.merchants import merchant_key
from app.finance.service import update_transaction_category
from app.imports import service
from app.imports.contracts import DraftCard, DraftWarning
from app.main import create_app
from app.storage.database import make_engine
from app.storage.models import (
    Card,
    Category,
    ImportRun,
    ImportRunFile,
    MerchantCategory,
    SourceDocument,
    Statement,
    Transaction,
)


@pytest.mark.parametrize("manual_edit", [False, True])
def test_reparse_review_document_after_adapter_upgrade(tmp_path, monkeypatch, manual_edit):
    engine = make_engine(tmp_path / "test.sqlite3")
    config = Config("alembic.ini")
    config.attributes["engine"] = engine
    command.upgrade(config, "head")
    inbox = tmp_path / "inbox"
    inbox.mkdir()
    archive = tmp_path / "archive"
    fixture = Path(__file__).parent / "fixtures" / "synthetic" / "layout-exercise.pdf"
    (inbox / "synthetic.pdf").write_bytes(fixture.read_bytes())
    parse = service.parse_itau_pdf_bytes

    def old_parser(*args, **kwargs):
        draft = parse(*args, **kwargs)
        draft.warnings.append(DraftWarning(code="synthetic_test", message="Synthetic warning"))
        return draft

    with monkeypatch.context() as old:
        old.setattr(service, "ADAPTER_VERSION", "synthetic-previous-adapter")
        old.setattr(service, "parse_itau_pdf_bytes", old_parser)
        service.run_inbox_scan(engine, inbox_dir=inbox, archive_dir=archive)
    with Session(engine) as session, session.begin():
        document = session.scalars(select(SourceDocument)).one()
        statement_id = document.statement_id
        doc_id = document.id
        assert document.status == "needs_review"
        if manual_edit:
            session.scalars(select(Card).order_by(Card.id)).first().is_virtual = True

    run_id = service.run_inbox_scan(engine, inbox_dir=inbox, archive_dir=archive)
    with Session(engine) as session:
        document = session.scalars(select(SourceDocument)).one()
        statement = session.scalars(select(Statement)).one()
        result = session.scalars(select(ImportRunFile).where(ImportRunFile.run_id == run_id)).one()
        expected = "needs_review" if manual_edit else "accepted"
        assert document.id == doc_id
        assert document.statement_id == statement.id == statement_id
        assert document.status == statement.status == result.status == expected
        if manual_edit:
            assert session.scalar(select(Card.id).where(Card.is_virtual)) is not None
    engine.dispose()



def _scan_setup(tmp_path):
    engine = make_engine(tmp_path / "test.sqlite3")
    config = Config("alembic.ini")
    config.attributes["engine"] = engine
    command.upgrade(config, "head")
    inbox = tmp_path / "inbox"
    inbox.mkdir()
    fixture = Path(__file__).parent / "fixtures" / "synthetic" / "layout-exercise.pdf"
    (inbox / "synthetic.pdf").write_bytes(fixture.read_bytes())
    return engine, inbox, tmp_path / "archive"


def test_retry_keeps_edited_card_without_rows_and_settles(tmp_path, monkeypatch):
    engine, inbox, archive = _scan_setup(tmp_path)
    parse = service.parse_itau_pdf_bytes

    def old_parser(*args, **kwargs):
        draft = parse(*args, **kwargs)
        draft.cards.append(
            DraftCard(source_key="card-9009-extra", last4="9009", printed_holder="Synthetic")
        )
        draft.warnings.append(DraftWarning(code="synthetic_test", message="Synthetic warning"))
        return draft

    with monkeypatch.context() as old:
        old.setattr(service, "ADAPTER_VERSION", "synthetic-previous-adapter")
        old.setattr(service, "parse_itau_pdf_bytes", old_parser)
        service.run_inbox_scan(engine, inbox_dir=inbox, archive_dir=archive)
    with Session(engine) as session, session.begin():
        card = session.scalars(select(Card).where(Card.source_key.endswith(":card-9009-extra")))
        card.one().is_virtual = True

    retry_run = service.run_inbox_scan(engine, inbox_dir=inbox, archive_dir=archive)
    settled_run = service.run_inbox_scan(engine, inbox_dir=inbox, archive_dir=archive)
    with Session(engine) as session:
        document = session.scalars(select(SourceDocument)).one()
        assert document.status == "needs_review"
        assert document.adapter_version == "synthetic-previous-adapter"
        assert document.retry_adapter_version == service.ADAPTER_VERSION
        assert session.get(ImportRun, retry_run).status == "completed"
        retry_file = session.scalars(
            select(ImportRunFile).where(ImportRunFile.run_id == retry_run)
        ).one()
        assert retry_file.status == "needs_review"
        assert retry_file.statement_id == document.statement_id
        settled_file = session.scalars(
            select(ImportRunFile).where(ImportRunFile.run_id == settled_run)
        ).one()
        assert settled_file.status == "duplicate"
    engine.dispose()


def _categories_by_description(session: Session) -> dict[str, set[str]]:
    result: dict[str, set[str]] = {}
    for description, category_id in session.execute(
        select(Transaction.description, Transaction.category_id)
    ):
        result.setdefault(description, set()).add(category_id)
    return result


def test_new_import_takes_merchant_rule_else_kind_default(tmp_path):
    engine, inbox, archive = _scan_setup(tmp_path)
    with Session(engine) as session, session.begin():
        session.add(Category(id="synthetic-market", name="Mercado sintético"))
        session.add(Category(id="fees", name="Tarifas"))
        session.flush()
        session.add(
            MerchantCategory(
                merchant_key=merchant_key("MERCADO EXEMPLO"),
                category_id="synthetic-market",
                updated_at=datetime.now(UTC),
            )
        )

    service.run_inbox_scan(engine, inbox_dir=inbox, archive_dir=archive)
    with Session(engine) as session:
        categories = _categories_by_description(session)
    assert categories["Mercado Exemplo"] == {"synthetic-market"}
    # Different merchant keys fall back to the kind default.
    assert categories["Estorno Mercado Exemplo"] == {"unassigned"}
    assert categories["Loja Exemplo"] == {"unassigned"}
    assert categories["Tarifa da conta"] == {"fees"}
    engine.dispose()


def test_merchant_rule_does_not_block_adapter_retry_and_reapplies(tmp_path, monkeypatch):
    engine, inbox, archive = _scan_setup(tmp_path)
    parse = service.parse_itau_pdf_bytes

    def old_parser(*args, **kwargs):
        draft = parse(*args, **kwargs)
        draft.warnings.append(DraftWarning(code="synthetic_test", message="Synthetic warning"))
        return draft

    with monkeypatch.context() as old:
        old.setattr(service, "ADAPTER_VERSION", "synthetic-previous-adapter")
        old.setattr(service, "parse_itau_pdf_bytes", old_parser)
        service.run_inbox_scan(engine, inbox_dir=inbox, archive_dir=archive)
    with Session(engine) as session:
        session.add(Category(id="synthetic-shop", name="Loja sintética"))
        session.commit()
        loja = session.scalars(
            select(Transaction).where(Transaction.description == "Loja Exemplo")
        ).first()
        old_ids = set(session.scalars(select(Transaction.id)))
        result = update_transaction_category(session, loja.id, "synthetic-shop")
        assert result.affected_transactions == 2  # duplicate-looking purchases both move
        assert session.scalars(select(SourceDocument)).one().status == "needs_review"

    run_id = service.run_inbox_scan(engine, inbox_dir=inbox, archive_dir=archive)
    with Session(engine) as session:
        document = session.scalars(select(SourceDocument)).one()
        result_file = session.scalars(
            select(ImportRunFile).where(ImportRunFile.run_id == run_id)
        ).one()
        assert document.status == result_file.status == "accepted"
        assert document.adapter_version == service.ADAPTER_VERSION
        # The draft was re-parsed (new rows), and the merchant rule reapplied.
        assert old_ids.isdisjoint(set(session.scalars(select(Transaction.id))))
        categories = _categories_by_description(session)
        assert categories["Loja Exemplo"] == {"synthetic-shop"}
        assert categories["Mercado Exemplo"] == {"unassigned"}
    engine.dispose()


def test_persist_error_is_recorded_without_aborting_scan(tmp_path, monkeypatch):
    engine, inbox, archive = _scan_setup(tmp_path)

    def failing_persist(*args, **kwargs):
        raise ValueError("synthetic persistence failure")

    monkeypatch.setattr(service, "persist_draft", failing_persist)
    run_id = service.run_inbox_scan(engine, inbox_dir=inbox, archive_dir=archive)
    with Session(engine) as session:
        assert session.get(ImportRun, run_id).status == "completed"
        result = session.scalars(select(ImportRunFile)).one()
        assert result.status == "failed"
        assert "persist_error" in result.warnings_json
        assert session.scalars(select(Statement)).first() is None
    engine.dispose()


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
