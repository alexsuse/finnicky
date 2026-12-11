"""Safe folder scanner, deduplication, and atomic import persistence."""

from __future__ import annotations

import hashlib
import io
import json
import re
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from uuid import uuid4

import pdfplumber
from sqlalchemy import select, update
from sqlalchemy.engine import Engine
from sqlalchemy.orm import Session

from app.imports.adapters.itau.parser import parse_itau_pdf_bytes
from app.imports.archive import store_immutable_pdf
from app.imports.contracts import BillImportDraft
from app.storage.models import (
    Account,
    Card,
    Category,
    ImportRun,
    ImportRunFile,
    SourceDocument,
    Statement,
    Transaction,
)

ADAPTER_VERSION = "itau-v1"
DEFAULT_MAX_PDF_BYTES = 25 * 1024 * 1024
DEFAULT_MAX_PDF_PAGES = 200
DEFAULT_MAX_FILES_PER_RUN = 100

_BRL_NUMBER_RE = re.compile(r"^\s*(-?)(\d[\d.]*),(\d{2})\s*$")


class InboxNotReadyError(RuntimeError):
    """Raised when the configured inbox directory cannot be scanned."""


@dataclass(frozen=True)
class ImportLimits:
    max_pdf_bytes: int = DEFAULT_MAX_PDF_BYTES
    max_pdf_pages: int = DEFAULT_MAX_PDF_PAGES
    max_files_per_run: int = DEFAULT_MAX_FILES_PER_RUN


def parse_optional_centavos(text: str | None) -> int | None:
    """Parse a printed decimal amount like '40,00' into integer centavos."""
    if not text:
        return None
    match = _BRL_NUMBER_RE.match(text)
    if not match:
        return None
    sign, whole, frac = match.groups()
    digits = f"{whole.replace('.', '')}{frac}"
    value = int(digits)
    return -value if sign == "-" else value


def _ensure_account_and_default_category(session: Session, draft: BillImportDraft) -> Category:
    account = session.get(Account, draft.account_source_key)
    if account is None:
        session.add(
            Account(
                id=draft.account_source_key,
                institution=draft.source,
                label=draft.account_source_key,
            )
        )
        session.flush()

    unassigned = session.get(Category, "unassigned")
    if unassigned is None:
        unassigned = Category(id="unassigned", name="Sem categoria")
        session.add(unassigned)
        session.flush()
    return unassigned


def _default_category_id(session: Session, kind: str) -> str:
    if kind == "iof" and session.get(Category, "tax") is not None:
        return "tax"
    if kind == "fee" and session.get(Category, "fees") is not None:
        return "fees"
    return "unassigned"


def _compute_warnings_and_status(draft: BillImportDraft) -> tuple[list[dict], str]:
    warnings = [w.model_dump() for w in draft.warnings]
    spending = sum(t.amount_centavos for t in draft.transactions)
    expected_due = (
        draft.previous_balance_centavos
        - draft.payments_centavos
        + spending
        + draft.adjustments_centavos
    )
    if expected_due != draft.amount_due_centavos and not any(
        w.get("code") == "reconciliation_mismatch" for w in warnings
    ):
        warnings.append(
            {
                "code": "reconciliation_mismatch",
                "message": (
                    f"Computed amount due ({expected_due}) differs from reported "
                    f"amount due ({draft.amount_due_centavos})"
                ),
                "source_page": None,
            }
        )
    status = "needs_review" if warnings else "accepted"
    return warnings, status


def persist_draft(
    session: Session,
    *,
    draft: BillImportDraft,
    run_id: str,
    archive_key: str,
    original_filename: str,
    file_size_bytes: int,
    adapter_version: str = ADAPTER_VERSION,
) -> tuple[SourceDocument, Statement | None, list[dict], str]:
    """Persist a parsed BillImportDraft atomically within the caller's transaction."""
    _ensure_account_and_default_category(session, draft)

    existing_stmt = session.scalar(
        select(Statement).where(
            Statement.account_id == draft.account_source_key,
            Statement.due_date == draft.due_date,
        )
    )
    now = datetime.now(UTC)

    if existing_stmt is not None:
        warnings = [
            {
                "code": "duplicate_statement_key",
                "message": (
                    "A different file for an existing statement was detected and requires review"
                ),
                "source_page": None,
            }
        ]
        doc = SourceDocument(
            id=str(uuid4()),
            run_id=run_id,
            sha256=draft.content_sha256,
            archive_key=archive_key,
            original_filename=original_filename,
            file_size_bytes=file_size_bytes,
            adapter_version=adapter_version,
            status="needs_review",
            warnings_json=json.dumps(warnings),
            statement_id=None,
            created_at=now,
        )
        session.add(doc)
        session.flush()
        return doc, None, warnings, "needs_review"

    warnings, status = _compute_warnings_and_status(draft)

    card_id_by_source_key: dict[str, str] = {}
    for draft_card in draft.cards:
        # The adapter has no stable card identifier across statements.
        card = Card(
            id=str(uuid4()),
            account_id=draft.account_source_key,
            source_key=f"{draft.content_sha256}:{draft_card.source_key}",
            last4=draft_card.last4,
            holder_id=None,
            printed_holder=draft_card.printed_holder,
        )
        session.add(card)
        card_id_by_source_key[draft_card.source_key] = card.id
    session.flush()

    statement = Statement(
        id=str(uuid4()),
        account_id=draft.account_source_key,
        source_key=draft.due_date.isoformat(),
        due_date=draft.due_date,
        month=draft.due_date.strftime("%Y-%m"),
        amount_due_centavos=draft.amount_due_centavos,
        previous_balance_centavos=draft.previous_balance_centavos,
        payments_centavos=draft.payments_centavos,
        adjustments_centavos=draft.adjustments_centavos,
        status=status,
        source=draft.source,
        adjustment_explanation=draft.adjustment_explanation,
        card_subtotals_json=json.dumps([c.model_dump() for c in draft.cards]),
    )
    session.add(statement)
    session.flush()

    for draft_tx in draft.transactions:
        tx = Transaction(
            id=str(uuid4()),
            statement_id=statement.id,
            card_id=(
                card_id_by_source_key[draft_tx.card_source_key]
                if draft_tx.card_source_key is not None
                else None
            ),
            source_row_key=draft_tx.source_row_key,
            raw_date=draft_tx.raw_date,
            purchase_date=draft_tx.purchase_date,
            description=draft_tx.description,
            amount_centavos=draft_tx.amount_centavos,
            kind=draft_tx.kind,
            category_id=_default_category_id(session, draft_tx.kind),
            installment_current=draft_tx.installment_current,
            installment_total=draft_tx.installment_total,
            source_page=draft_tx.source_page,
            bank_category=draft_tx.bank_category,
            original_currency=draft_tx.original_currency,
            original_amount_text=draft_tx.original_amount_text,
            original_amount_centavos=parse_optional_centavos(draft_tx.original_amount_text),
            conversion_rate_text=draft_tx.conversion_rate_text,
        )
        session.add(tx)

    doc = SourceDocument(
        id=str(uuid4()),
        run_id=run_id,
        sha256=draft.content_sha256,
        archive_key=archive_key,
        original_filename=original_filename,
        file_size_bytes=file_size_bytes,
        adapter_version=adapter_version,
        status=status,
        warnings_json=json.dumps(warnings),
        statement_id=statement.id,
        created_at=now,
    )
    session.add(doc)
    session.flush()
    return doc, statement, warnings, status


def _record_failed_run_file(
    session: Session,
    *,
    run_id: str,
    filename: str,
    code: str,
    message: str,
    sha256: str | None = None,
    source_document_id: str | None = None,
) -> None:
    warnings = [{"code": code, "message": message, "source_page": None}]
    session.add(
        ImportRunFile(
            id=str(uuid4()),
            run_id=run_id,
            source_document_id=source_document_id,
            statement_id=None,
            filename=filename,
            sha256=sha256,
            status="failed",
            warnings_json=json.dumps(warnings),
            message=message,
        )
    )


def _read_bounded_pdf(path: Path, max_bytes: int) -> bytes:
    with open(path, "rb") as fh:
        data = fh.read(max_bytes + 1)
    if len(data) > max_bytes:
        raise ValueError("File exceeds maximum allowed size")
    return data


def _check_pdf_page_count(data: bytes, max_pages: int) -> None:
    with pdfplumber.open(io.BytesIO(data)) as pdf:
        if len(pdf.pages) > max_pages:
            raise ValueError("PDF exceeds maximum allowed page count")


def start_import_run(engine: Engine) -> str:
    run_id = str(uuid4())
    now = datetime.now(UTC)
    with Session(engine) as session, session.begin():
        # The app's single scanner holds the dispatch lock when reserving a run.
        session.execute(
            update(ImportRun)
            .where(ImportRun.status == "running")
            .values(status="interrupted", finished_at=now)
        )
        session.add(ImportRun(id=run_id, started_at=now, status="running"))
    return run_id


def run_inbox_scan(
    engine: Engine,
    *,
    inbox_dir: Path,
    archive_dir: Path,
    run_id: str | None = None,
    account_source_key: str = "itau",
    limits: ImportLimits | None = None,
) -> str:
    """Scan the configured inbox folder serially and persist results."""
    cfg = limits or ImportLimits()
    run_id = run_id or start_import_run(engine)

    try:
        inbox_root = inbox_dir.resolve()
        if not inbox_root.is_dir():
            raise InboxNotReadyError("Configured inbox directory is not available")
        entries = sorted(inbox_root.iterdir(), key=lambda p: p.name)
        pdf_processed = 0

        for entry in entries:
            if entry.suffix.lower() != ".pdf":
                continue
            if pdf_processed >= cfg.max_files_per_run:
                break
            pdf_processed += 1
            if entry.is_symlink() or not entry.resolve().is_relative_to(inbox_root):
                with Session(engine) as session, session.begin():
                    _record_failed_run_file(
                        session,
                        run_id=run_id,
                        filename=entry.name,
                        code="symlink_rejected",
                        message="Linked PDF was rejected",
                    )
                continue

            if not entry.is_file():
                continue

            try:
                file_size = entry.stat().st_size
            except OSError:
                with Session(engine) as session, session.begin():
                    _record_failed_run_file(
                        session,
                        run_id=run_id,
                        filename=entry.name,
                        code="read_error",
                        message="Unable to inspect PDF file",
                    )
                continue

            if file_size <= 0 or file_size > cfg.max_pdf_bytes:
                with Session(engine) as session, session.begin():
                    _record_failed_run_file(
                        session,
                        run_id=run_id,
                        filename=entry.name,
                        code="file_size_limit",
                        message="PDF file is empty or exceeds maximum allowed size",
                    )
                continue

            try:
                data = _read_bounded_pdf(entry, cfg.max_pdf_bytes)
            except (OSError, ValueError):
                with Session(engine) as session, session.begin():
                    _record_failed_run_file(
                        session,
                        run_id=run_id,
                        filename=entry.name,
                        code="file_size_limit",
                        message="PDF file could not be read within size limits",
                    )
                continue

            if not data.startswith(b"%PDF-"):
                with Session(engine) as session, session.begin():
                    _record_failed_run_file(
                        session,
                        run_id=run_id,
                        filename=entry.name,
                        code="invalid_pdf_header",
                        message="File does not have a valid PDF header",
                    )
                continue

            sha256 = hashlib.sha256(data).hexdigest()

            with Session(engine) as session:
                existing_doc = session.scalar(
                    select(SourceDocument).where(SourceDocument.sha256 == sha256)
                )
            if existing_doc is not None:
                with Session(engine) as session, session.begin():
                    session.add(
                        ImportRunFile(
                            id=str(uuid4()),
                            run_id=run_id,
                            source_document_id=existing_doc.id,
                            statement_id=existing_doc.statement_id,
                            filename=entry.name,
                            sha256=sha256,
                            status="failed" if existing_doc.status == "failed" else "duplicate",
                            warnings_json=existing_doc.warnings_json,
                            message="Exact duplicate of already imported document",
                        )
                    )
                continue

            try:
                _check_pdf_page_count(data, cfg.max_pdf_pages)
            except ValueError:
                with Session(engine) as session, session.begin():
                    _record_failed_run_file(
                        session,
                        run_id=run_id,
                        filename=entry.name,
                        code="page_limit_exceeded",
                        message="PDF exceeds maximum allowed page count",
                        sha256=sha256,
                    )
                continue
            except Exception:
                with Session(engine) as session, session.begin():
                    _record_failed_run_file(
                        session,
                        run_id=run_id,
                        filename=entry.name,
                        code="parse_error",
                        message="Failed to parse PDF document",
                        sha256=sha256,
                    )
                continue

            archive_key = store_immutable_pdf(archive_dir, sha256, data)

            try:
                draft = parse_itau_pdf_bytes(
                    data, source_key=entry.name, account_source_key=account_source_key
                )
            except Exception:
                doc_id = str(uuid4())
                warnings = [
                    {
                        "code": "parse_error",
                        "message": "Failed to parse PDF statement",
                        "source_page": None,
                    }
                ]
                with Session(engine) as session, session.begin():
                    session.add(
                        SourceDocument(
                            id=doc_id,
                            run_id=run_id,
                            sha256=sha256,
                            archive_key=archive_key,
                            original_filename=entry.name,
                            file_size_bytes=len(data),
                            adapter_version=ADAPTER_VERSION,
                            status="failed",
                            warnings_json=json.dumps(warnings),
                            statement_id=None,
                            created_at=datetime.now(UTC),
                        )
                    )
                    session.flush()
                    session.add(
                        ImportRunFile(
                            id=str(uuid4()),
                            run_id=run_id,
                            source_document_id=doc_id,
                            statement_id=None,
                            filename=entry.name,
                            sha256=sha256,
                            status="failed",
                            warnings_json=json.dumps(warnings),
                            message="Failed to parse PDF statement",
                        )
                    )
                continue

            with Session(engine) as session, session.begin():
                doc, statement, warnings, status = persist_draft(
                    session,
                    draft=draft,
                    run_id=run_id,
                    archive_key=archive_key,
                    original_filename=entry.name,
                    file_size_bytes=len(data),
                )
                session.add(
                    ImportRunFile(
                        id=str(uuid4()),
                        run_id=run_id,
                        source_document_id=doc.id,
                        statement_id=statement.id if statement else None,
                        filename=entry.name,
                        sha256=sha256,
                        status=status,
                        warnings_json=json.dumps(warnings),
                        message=None,
                    )
                )

        with Session(engine) as session, session.begin():
            run = session.get(ImportRun, run_id)
            if run is not None:
                run.status = "completed"
                run.finished_at = datetime.now(UTC)
    except Exception:
        with Session(engine) as session, session.begin():
            run = session.get(ImportRun, run_id)
            if run is not None:
                run.status = "failed"
                run.finished_at = datetime.now(UTC)
                run.error_message = "Import run failed unexpectedly"
        raise

    return run_id
