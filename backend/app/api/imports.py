import json
from datetime import datetime
from pathlib import Path
from typing import Literal

from fastapi import APIRouter, BackgroundTasks, Depends, HTTPException, Request
from fastapi.responses import FileResponse
from pydantic import BaseModel
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.auth.security import get_db, require_csrf, require_session
from app.imports.archive import resolve_archived_pdf, safe_download_filename
from app.imports.service import (
    DEFAULT_MAX_PDF_BYTES,
    DEFAULT_MAX_PDF_PAGES,
    run_inbox_scan,
    start_import_run,
)
from app.storage.models import ImportRun, ImportRunFile, SourceDocument, Statement

router = APIRouter(prefix="/api", tags=["imports"])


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
    if config is None:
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
        folder_scan=config is not None,
        upload=False,  # ING-03 enables uploads.
        max_file_bytes=DEFAULT_MAX_PDF_BYTES,
        max_pages=DEFAULT_MAX_PDF_PAGES,
    )


UPLOAD_FILENAME_HEADER = "X-Upload-Filename"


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
def upload(request: Request):
    """Import one PDF sent as the raw request body (ING-03)."""
    raise HTTPException(501, "Uploads are not available yet")


@router.get(
    "/import-runs/{run_id}", response_model=ImportResult, dependencies=[Depends(require_session)]
)
def status(run_id: str, db: Session = Depends(get_db)):
    run = db.get(ImportRun, run_id)
    if run is None:
        raise HTTPException(404, "Import run not found")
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
    path = resolve_archived_pdf(Path(config[1]), doc.archive_key)
    if path is None:
        raise HTTPException(404, "Original document not found")
    return FileResponse(
        path,
        media_type="application/pdf",
        filename=safe_download_filename(doc.original_filename),
        headers={"Cache-Control": "no-store", "X-Content-Type-Options": "nosniff"},
    )
