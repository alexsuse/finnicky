"""OFX statement import entry point. FND-03 stub; ING-04 implements parsing and persistence."""

from __future__ import annotations

from pathlib import Path

from sqlalchemy.engine import Engine
from sqlalchemy.orm import Session

OFX_ADAPTER_VERSION = "itau-ofx-v1"


def import_ofx_bytes(
    engine: Engine,
    *,
    run_id: str,
    filename: str,
    data: bytes,
    archive_dir: Path,
) -> None:
    """Import one OFX statement's bytes into a run.

    Contract (ING-04): archive the bytes as ``<sha>.ofx``, deduplicate the file by SHA-256,
    parse, persist an accepted or needs_review BankStatement with its SourceDocument, add
    new rows by (account, FITID), match card-bill payments, and record one ImportRunFile.
    Never raise for a bad file; record it as failed.
    """
    from app.imports.service import _record_failed_run_file

    with Session(engine) as session, session.begin():
        _record_failed_run_file(
            session,
            run_id=run_id,
            filename=filename,
            code="unsupported_format",
            message="OFX statements are not supported yet",
        )
