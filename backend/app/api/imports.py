import json
import unicodedata
from datetime import datetime
from pathlib import Path
from typing import Literal, NamedTuple
from urllib.parse import unquote

from fastapi import APIRouter, BackgroundTasks, Depends, HTTPException, Request
from fastapi.responses import FileResponse
from pydantic import BaseModel
from sqlalchemy import select
from sqlalchemy.orm import Session
from starlette.concurrency import run_in_threadpool

from app.auth.security import get_db, require_csrf, require_session
from app.imports.archive import resolve_archived_pdf, safe_download_filename
from app.imports.service import (
    DEFAULT_MAX_PDF_BYTES,
    DEFAULT_MAX_PDF_PAGES,
    finish_import_run,
    import_pdf_bytes,
    run_inbox_scan,
    start_import_run,
)
from app.storage.models import ImportRun, ImportRunFile, SourceDocument, Statement

router = APIRouter(prefix="/api", tags=["imports"])


class ImportConfig(NamedTuple):
    """Import-mode settings. ``inbox`` is optional; uploads need only the archive."""

    inbox: Path | None
    archive: Path
    account: str


class ImportStarted(BaseModel):
    id: str


class ImportWarning(BaseModel):
    code: str
    message: str
    source_page: int | None


class ImportFile(BaseModel):
    filename: str
    status: Literal["accepted", "needs_review", "duplicate", "failed"]
    source_document_id: str | None
    report_month: str | None
    warnings: list[ImportWarning]


class ImportCapabilities(BaseModel):
    folder_scan: bool
    upload: bool
    max_file_bytes: int
    max_pages: int


class ImportResult(BaseModel):
    id: str
    started_at: datetime
    finished_at: datetime | None
    status: Literal["running", "completed", "failed", "interrupted"]
    files: list[ImportFile]


@router.get(
    "/source-documents/review", response_model=list[ImportFile],
    dependencies=[Depends(require_session)],
)
def review_queue(db: Session = Depends(get_db)):
    documents = db.scalars(
        select(SourceDocument)
        .where(SourceDocument.status == "needs_review")
        .order_by(SourceDocument.created_at.desc(), SourceDocument.id)
    )
    return [
        ImportFile(
            filename=document.original_filename,
            status="needs_review",
            source_document_id=document.id,
            report_month=None,
            warnings=json.loads(document.warnings_json),
        )
        for document in documents
    ]


@router.post(
    "/import-runs",
    status_code=202,
    response_model=ImportStarted,
    dependencies=[Depends(require_csrf)],
)
def scan(request: Request, background: BackgroundTasks):
    config = request.app.state.import_config
    if config is None or config.inbox is None:
        raise HTTPException(409, "Statement inbox is not configured")
    inbox, archive, account = config
    if not inbox.is_dir():
        raise HTTPException(409, "Statement inbox is unavailable")
    lock = request.app.state.scan_lock
    if not lock.acquire(blocking=False):
        raise HTTPException(409, "A scan is already running")
    database = request.app.state.database
    try:
        run_id = start_import_run(database)
    except Exception:
        lock.release()
        raise

    def process():
        try:
            run_inbox_scan(
                database, inbox_dir=inbox, archive_dir=archive,
                run_id=run_id, account_source_key=account,
            )
        except Exception:
            # The service records a sanitized failure on the run.
            return
        finally:
            lock.release()

    background.add_task(process)
    return ImportStarted(id=run_id)


@router.get(
    "/import-config", response_model=ImportCapabilities, dependencies=[Depends(require_session)]
)
def import_config(request: Request):
    config = request.app.state.import_config
    return ImportCapabilities(
        folder_scan=config is not None and config.inbox is not None,
        upload=config is not None,
        max_file_bytes=DEFAULT_MAX_PDF_BYTES,
        max_pages=DEFAULT_MAX_PDF_PAGES,
    )


UPLOAD_FILENAME_HEADER = "X-Upload-Filename"
UPLOAD_FALLBACK_FILENAME = "fatura.pdf"
MAX_UPLOAD_FILENAME_CHARS = 255


def sanitize_upload_filename(raw: str | None) -> str:
    """Decode a percent-encoded UTF-8 filename for display only; never a filesystem path."""
    if not raw:
        return UPLOAD_FALLBACK_FILENAME
    try:
        text = unquote(raw, encoding="utf-8", errors="strict")
    except UnicodeDecodeError:
        return UPLOAD_FALLBACK_FILENAME
    text = text.replace("\\", "/").rsplit("/", 1)[-1]
    text = "".join(ch for ch in text if not unicodedata.category(ch).startswith("C"))
    text = text.strip()
    if not text.strip("."):
        return UPLOAD_FALLBACK_FILENAME
    if len(text) > MAX_UPLOAD_FILENAME_CHARS:
        suffix = ".pdf" if text.lower().endswith(".pdf") else ""
        text = text[: MAX_UPLOAD_FILENAME_CHARS - len(suffix)] + suffix
    return text


async def _read_limited_body(request: Request, limit: int) -> bytes:
    body = bytearray()
    async for chunk in request.stream():
        body.extend(chunk)
        if len(body) > limit:
            raise HTTPException(413, "PDF exceeds the maximum allowed size")
    return bytes(body)


@router.post(
    "/import-uploads",
    response_model=ImportResult,
    dependencies=[Depends(require_csrf)],
    openapi_extra={
        "requestBody": {
            "required": True,
            "content": {"application/pdf": {"schema": {"type": "string", "format": "binary"}}},
        },
        "parameters": [{
            "name": UPLOAD_FILENAME_HEADER,
            "in": "header",
            "required": True,
            "description": "Percent-encoded UTF-8 display filename; never used as a path.",
            "schema": {"type": "string"},
        }],
    },
)
async def upload(request: Request):
    """Import one PDF sent as the raw request body (ING-03)."""
    config = request.app.state.import_config
    if config is None:
        raise HTTPException(409, "Import mode is not configured")
    media_type = request.headers.get("content-type", "").split(";", 1)[0].strip().lower()
    if media_type != "application/pdf":
        raise HTTPException(415, "Send the file as application/pdf")
    declared = request.headers.get("content-length")
    if declared is not None:
        try:
            declared_bytes = int(declared)
        except ValueError:
            raise HTTPException(400, "Invalid Content-Length") from None
        if declared_bytes > DEFAULT_MAX_PDF_BYTES:
            raise HTTPException(413, "PDF exceeds the maximum allowed size")
    filename = sanitize_upload_filename(request.headers.get(UPLOAD_FILENAME_HEADER))
    data = await _read_limited_body(request, DEFAULT_MAX_PDF_BYTES)

    lock = request.app.state.scan_lock
    if not lock.acquire(blocking=False):
        raise HTTPException(409, "Another import is already running")
    try:
        return await run_in_threadpool(
            _import_upload, request.app.state.database, config, filename, data
        )
    finally:
        lock.release()


def _import_upload(database, config: ImportConfig, filename: str, data: bytes) -> ImportResult:
    run_id = start_import_run(database)
    try:
        import_pdf_bytes(
            database, run_id=run_id, filename=filename, data=data,
            archive_dir=config.archive, account_source_key=config.account,
        )
    except Exception:
        # The service records a generic failure message on the run; no details leak.
        finish_import_run(database, run_id, "failed")
    else:
        finish_import_run(database, run_id)
    with Session(database) as db:
        result = _import_result(db, run_id)
    if result is None:
        raise HTTPException(500, "Import run was not recorded")
    return result


@router.get(
    "/import-runs/{run_id}", response_model=ImportResult, dependencies=[Depends(require_session)]
)
def status(run_id: str, db: Session = Depends(get_db)):
    result = _import_result(db, run_id)
    if result is None:
        raise HTTPException(404, "Import run not found")
    return result


def _import_result(db: Session, run_id: str) -> ImportResult | None:
    run = db.get(ImportRun, run_id)
    if run is None:
        return None
    rows = db.execute(
        select(ImportRunFile, Statement.month)
        .outerjoin(
            Statement,
            (Statement.id == ImportRunFile.statement_id) & (Statement.status == "accepted"),
        )
        .where(ImportRunFile.run_id == run_id)
        .order_by(ImportRunFile.filename, ImportRunFile.id)
    )
    return ImportResult(
        id=run.id,
        started_at=run.started_at,
        finished_at=run.finished_at,
        status=run.status,
        files=[
            ImportFile(
                filename=row.filename,
                status=row.status,
                source_document_id=row.source_document_id,
                report_month=month,
                warnings=json.loads(row.warnings_json),
            )
            for row, month in rows
        ],
    )


@router.get(
    "/source-documents/{document_id}/download",
    response_class=FileResponse,
    dependencies=[Depends(require_session)],
)
def download(document_id: str, request: Request, db: Session = Depends(get_db)):
    doc = db.get(SourceDocument, document_id)
    config = request.app.state.import_config
    if doc is None or config is None:
        raise HTTPException(404, "Original document not found")
    path = resolve_archived_pdf(config.archive, doc.archive_key)
    if path is None:
        raise HTTPException(404, "Original document not found")
    return FileResponse(
        path,
        media_type="application/pdf",
        filename=safe_download_filename(doc.original_filename),
        headers={"Cache-Control": "no-store", "X-Content-Type-Options": "nosniff"},
    )
