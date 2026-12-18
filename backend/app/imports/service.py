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
from sqlalchemy import delete, or_, select, update
from sqlalchemy.engine import Engine
from sqlalchemy.orm import Session

from app.finance.merchants import merchant_key
from app.imports.adapters.itau.parser import NoTextLayerError, parse_itau_pdf_bytes
from app.imports.archive import store_immutable_pdf
from app.imports.contracts import BillImportDraft
from app.imports.ofx.matching import match_card_payments_safely
from app.storage.models import (
    Account,
    Card,
    Category,
    ImportRun,
    ImportRunFile,
    MerchantCategory,
    SourceDocument,
    Statement,
    Transaction,
)

ADAPTER_VERSION = "itau-v2"
DEFAULT_MAX_PDF_BYTES = 25 * 1024 * 1024
DEFAULT_MAX_PDF_PAGES = 200
DEFAULT_MAX_FILES_PER_RUN = 100

_BRL_NUMBER_RE = re.compile(r"^\s*([-−–]?)\s*(\d[\d.]*),(\d{2})\s*$")
_IOF_WORD_RE = re.compile(r"\biof\b", re.IGNORECASE)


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
    return -value if sign else value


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


def _default_category_id(session: Session, kind: str, description: str = "") -> str:
    is_iof = kind == "iof" or (kind == "refund" and _IOF_WORD_RE.search(description))
    if is_iof and session.get(Category, "tax") is not None:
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


def _category_id(session: Session, kind: str, description: str, key: str) -> str:
    # The merchant rule wins over the kind default (CAT-02).
    rule = session.get(MerchantCategory, key)
    if rule is not None:
        return rule.category_id
    return _default_category_id(session, kind, description)


def _has_manual_edits(session: Session, statement_id: str, sha256: str) -> bool:
    # Merchant category rules are not manual edits: they reapply on every import.
    # Cards created from this document, including ones without transactions.
    assigned_card = select(Card.id).where(
        or_(
            Card.id.in_(
                select(Transaction.card_id).where(Transaction.statement_id == statement_id)
            ),
            Card.source_key.startswith(f"{sha256}:", autoescape=True),
        ),
        or_(Card.holder_id.is_not(None), Card.is_virtual),
    )
    return bool(session.scalar(select(assigned_card.exists())))


def persist_draft(
    session: Session,
    *,
    draft: BillImportDraft,
    run_id: str,
    archive_key: str,
    original_filename: str,
    file_size_bytes: int,
    adapter_version: str = ADAPTER_VERSION,
    retry_document_id: str | None = None,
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
    warnings, status = _compute_warnings_and_status(draft)
    retry_doc = session.get(SourceDocument, retry_document_id) if retry_document_id else None
    if retry_doc is not None:
        if retry_doc.sha256 != draft.content_sha256 or retry_doc.status == "accepted":
            raise ValueError("Invalid import retry")
        if retry_doc.statement_id is None and existing_stmt is not None:
            # A failed or duplicate document whose new parse lands on an existing statement
            # becomes an explicit duplicate for review, like a first import would.
            warnings = [_duplicate_statement_warning()]
            retry_doc.adapter_version = adapter_version
            retry_doc.retry_adapter_version = None
            retry_doc.status = "needs_review"
            retry_doc.warnings_json = json.dumps(warnings)
            session.flush()
            return retry_doc, None, warnings, "needs_review"
        if (
            warnings
            or (
                existing_stmt is not None
                and (
                    existing_stmt.id != retry_doc.statement_id
                    or existing_stmt.status != "needs_review"
                    or _has_manual_edits(session, existing_stmt.id, retry_doc.sha256)
                )
            )
            or (existing_stmt is None and retry_doc.statement_id is not None)
        ):
            # Keep the previous draft and its review state. Accepted data is never replaced.
            # Record the attempt so the same adapter does not re-parse these bytes every scan.
            retry_doc.retry_adapter_version = adapter_version
            session.flush()
            previous = (
                session.get(Statement, retry_doc.statement_id) if retry_doc.statement_id else None
            )
            return retry_doc, previous, json.loads(retry_doc.warnings_json), retry_doc.status
    elif existing_stmt is not None:
        warnings = [_duplicate_statement_warning()]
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

    card_id_by_source_key: dict[str, str] = {}
    for draft_card in draft.cards:
        # The adapter has no stable card identifier across statements.
        source_key = f"{draft.content_sha256}:{draft_card.source_key}"
        card = (
            session.scalar(
                select(Card).where(
                    Card.account_id == draft.account_source_key,
                    Card.source_key == source_key,
                )
            )
            if retry_doc is not None
            else None
        )
        if card is None:
            card = Card(
                id=str(uuid4()),
                account_id=draft.account_source_key,
                source_key=source_key,
                last4=draft_card.last4,
                holder_id=None,
                printed_holder=draft_card.printed_holder,
            )
            session.add(card)
        elif card.holder_id is not None or card.is_virtual:
            raise ValueError("Cannot replace a manually assigned card")  # guarded above
        else:
            card.last4 = draft_card.last4
            card.printed_holder = draft_card.printed_holder
        card_id_by_source_key[draft_card.source_key] = card.id
    session.flush()

    fields = dict(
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
    if existing_stmt is None:
        statement = Statement(id=str(uuid4()), **fields)
        session.add(statement)
    else:
        statement = existing_stmt
        session.execute(delete(Transaction).where(Transaction.statement_id == statement.id))
        # Unedited cards from the previous parse that the new parse no longer prints.
        session.execute(
            delete(Card).where(
                Card.source_key.startswith(f"{draft.content_sha256}:", autoescape=True),
                Card.id.not_in(list(card_id_by_source_key.values())),
                Card.holder_id.is_(None),
                Card.is_virtual.is_(False),
            )
        )
        for key, value in fields.items():
            setattr(statement, key, value)
    session.flush()

    for draft_tx in draft.transactions:
        key = merchant_key(draft_tx.description)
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
            merchant_key=key,
            amount_centavos=draft_tx.amount_centavos,
            kind=draft_tx.kind,
            category_id=_category_id(session, draft_tx.kind, draft_tx.description, key),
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

    doc = retry_doc or SourceDocument(
        id=str(uuid4()),
        run_id=run_id,
        sha256=draft.content_sha256,
        archive_key=archive_key,
        original_filename=original_filename,
        file_size_bytes=file_size_bytes,
        created_at=now,
    )
    doc.adapter_version = adapter_version
    doc.retry_adapter_version = None
    doc.status = status
    doc.warnings_json = json.dumps(warnings)
    doc.statement_id = statement.id
    session.add(doc)
    session.flush()
    return doc, statement, warnings, status


def _duplicate_statement_warning() -> dict:
    return {
        "code": "duplicate_statement_key",
        "message": "A different file for an existing statement was detected and requires review",
        "source_page": None,
    }


def _mark_retry_attempted(session: Session, document_id: str) -> None:
    document = session.get(SourceDocument, document_id)
    if document is not None and document.status != "accepted":
        document.retry_adapter_version = ADAPTER_VERSION


def _persist_scanned_file(
    session: Session,
    *,
    draft: BillImportDraft,
    run_id: str,
    archive_key: str,
    filename: str,
    sha256: str,
    file_size_bytes: int,
    retry_document_id: str | None,
) -> None:
    doc, statement, warnings, status = persist_draft(
        session,
        draft=draft,
        run_id=run_id,
        archive_key=archive_key,
        original_filename=filename,
        file_size_bytes=file_size_bytes,
        adapter_version=ADAPTER_VERSION,
        retry_document_id=retry_document_id,
    )
    session.add(
        ImportRunFile(
            id=str(uuid4()),
            run_id=run_id,
            source_document_id=doc.id,
            statement_id=statement.id if statement else None,
            filename=filename,
            sha256=sha256,
            status=status,
            warnings_json=json.dumps(warnings),
            message=None,
        )
    )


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


def detect_document_kind(data: bytes) -> str | None:
    """Return 'pdf' or 'ofx' from the file's own bytes; extensions are never trusted."""
    if data.startswith(b"%PDF-"):
        return "pdf"
    head = data[:512].lstrip(b"\xef\xbb\xbf \t\r\n")
    if head.startswith(b"OFXHEADER:") or (head.startswith(b"<?xml") and b"<?OFX" in head):
        return "ofx"
    return None


def import_document_bytes(
    engine: Engine,
    *,
    run_id: str,
    filename: str,
    data: bytes,
    archive_dir: Path,
    account_source_key: str = "itau",
    limits: ImportLimits | None = None,
) -> None:
    """Import one uploaded or scanned file: a PDF card bill or an OFX bank statement."""
    if detect_document_kind(data) == "ofx":
        from app.imports.ofx.service import import_ofx_bytes

        cfg = limits or ImportLimits()
        if len(data) > cfg.max_pdf_bytes:
            with Session(engine) as session, session.begin():
                _record_failed_run_file(
                    session,
                    run_id=run_id,
                    filename=filename,
                    code="file_size_limit",
                    message="File exceeds maximum allowed size",
                )
            return
        import_ofx_bytes(
            engine, run_id=run_id, filename=filename, data=data, archive_dir=archive_dir
        )
        return
    # PDFs and unknown content go through the PDF path, which rejects non-PDF headers.
    import_pdf_bytes(
        engine,
        run_id=run_id,
        filename=filename,
        data=data,
        archive_dir=archive_dir,
        account_source_key=account_source_key,
        limits=limits,
    )


def import_pdf_bytes(
    engine: Engine,
    *,
    run_id: str,
    filename: str,
    data: bytes,
    archive_dir: Path,
    account_source_key: str = "itau",
    limits: ImportLimits | None = None,
) -> None:
    """Import one PDF's bytes into a run: validate, deduplicate, archive, parse, persist.

    Shared by the folder scan and browser uploads. ``filename`` is display text only and
    never becomes a path. Every outcome is recorded as an ImportRunFile; a failure in one
    file never raises past this function except for database errors.
    """
    cfg = limits or ImportLimits()
    if not data or len(data) > cfg.max_pdf_bytes:
        with Session(engine) as session, session.begin():
            _record_failed_run_file(
                session,
                run_id=run_id,
                filename=filename,
                code="file_size_limit",
                message="PDF file is empty or exceeds maximum allowed size",
            )
        return

    if not data.startswith(b"%PDF-"):
        with Session(engine) as session, session.begin():
            _record_failed_run_file(
                session,
                run_id=run_id,
                filename=filename,
                code="invalid_pdf_header",
                message="File does not have a valid PDF header",
            )
        return

    sha256 = hashlib.sha256(data).hexdigest()

    with Session(engine) as session:
        existing_doc = session.scalar(
            select(SourceDocument).where(SourceDocument.sha256 == sha256)
        )
    if existing_doc is not None and (
        existing_doc.status == "accepted"
        or ADAPTER_VERSION
        in (existing_doc.adapter_version, existing_doc.retry_adapter_version)
    ):
        with Session(engine) as session, session.begin():
            session.add(
                ImportRunFile(
                    id=str(uuid4()),
                    run_id=run_id,
                    source_document_id=existing_doc.id,
                    statement_id=existing_doc.statement_id,
                    filename=filename,
                    sha256=sha256,
                    status="failed" if existing_doc.status == "failed" else "duplicate",
                    warnings_json=existing_doc.warnings_json,
                    message="Exact duplicate of already imported document",
                )
            )
        return

    try:
        _check_pdf_page_count(data, cfg.max_pdf_pages)
    except ValueError:
        with Session(engine) as session, session.begin():
            _record_failed_run_file(
                session,
                run_id=run_id,
                filename=filename,
                code="page_limit_exceeded",
                message="PDF exceeds maximum allowed page count",
                sha256=sha256,
            )
        return
    except Exception:
        with Session(engine) as session, session.begin():
            _record_failed_run_file(
                session,
                run_id=run_id,
                filename=filename,
                code="parse_error",
                message="Failed to parse PDF document",
                sha256=sha256,
            )
        return

    archive_key = store_immutable_pdf(archive_dir, sha256, data)

    try:
        draft = parse_itau_pdf_bytes(
            data, source_key=filename, account_source_key=account_source_key
        )
    except Exception as exc:
        if isinstance(exc, NoTextLayerError):
            code = "no_text_layer"
            message = "PDF has no readable text (scanned or printed as an image)"
        else:
            code, message = "parse_error", "Failed to parse PDF statement"
        if existing_doc is not None:
            with Session(engine) as session, session.begin():
                _mark_retry_attempted(session, existing_doc.id)
                _record_failed_run_file(
                    session,
                    run_id=run_id,
                    filename=filename,
                    code=code,
                    message=message,
                    sha256=sha256,
                    source_document_id=existing_doc.id,
                )
            return
        doc_id = str(uuid4())
        warnings = [{"code": code, "message": message, "source_page": None}]
        with Session(engine) as session, session.begin():
            session.add(
                SourceDocument(
                    id=doc_id,
                    run_id=run_id,
                    sha256=sha256,
                    archive_key=archive_key,
                    original_filename=filename,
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
                    filename=filename,
                    sha256=sha256,
                    status="failed",
                    warnings_json=json.dumps(warnings),
                    message=message,
                )
            )
        return

    try:
        with Session(engine) as session, session.begin():
            _persist_scanned_file(
                session,
                draft=draft,
                run_id=run_id,
                archive_key=archive_key,
                filename=filename,
                sha256=sha256,
                file_size_bytes=len(data),
                retry_document_id=existing_doc.id if existing_doc is not None else None,
            )
    except Exception:
        # One file must not abort the scan; its transaction was rolled back.
        with Session(engine) as session, session.begin():
            if existing_doc is not None:
                _mark_retry_attempted(session, existing_doc.id)
            _record_failed_run_file(
                session,
                run_id=run_id,
                filename=filename,
                code="persist_error",
                message="Failed to save the parsed statement",
                sha256=sha256,
                source_document_id=existing_doc.id if existing_doc is not None else None,
            )
        return
    # Link this bill's payment if its checking-account debit was imported first (D15).
    match_card_payments_safely(engine)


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


def finish_import_run(engine: Engine, run_id: str, status: str = "completed") -> None:
    with Session(engine) as session, session.begin():
        run = session.get(ImportRun, run_id)
        if run is not None:
            run.status = status
            run.finished_at = datetime.now(UTC)
            if status == "failed":
                run.error_message = "Import run failed unexpectedly"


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
            if entry.suffix.lower() not in (".pdf", ".ofx"):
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

            import_document_bytes(
                engine,
                run_id=run_id,
                filename=entry.name,
                data=data,
                archive_dir=archive_dir,
                account_source_key=account_source_key,
                limits=cfg,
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
