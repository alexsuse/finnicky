"""Itaú OFX checking-account statement import (ING-04).

Archive the bytes, deduplicate the file by SHA-256, parse, persist an accepted or
needs_review BankStatement with its SourceDocument, add new rows by (account, FITID),
match card-bill payments, and record one ImportRunFile. Files with warnings create no
rows. Never logs memos, amounts or account numbers.
"""

from __future__ import annotations

import hashlib
import json
import logging
from collections import Counter
from datetime import UTC, date, datetime
from pathlib import Path
from uuid import uuid4

from sqlalchemy import select
from sqlalchemy.engine import Engine
from sqlalchemy.orm import Session

from app.finance.merchants import merchant_key
from app.finance.treatments import default_bank_treatment
from app.imports.archive import store_immutable_document
from app.imports.ofx.matching import match_card_payments_safely
from app.imports.ofx.parser import OfxParseError, OfxStatement, parse_ofx_bytes
from app.storage.models import (
    BankAccount,
    BankStatement,
    BankTransaction,
    Category,
    ImportRunFile,
    MerchantCategory,
    MerchantTreatment,
    SourceDocument,
)

OFX_ADAPTER_VERSION = "itau-ofx-v1"
INSTITUTION = "itau"

logger = logging.getLogger(__name__)


def _warning(code: str, message: str) -> dict:
    return {"code": code, "message": message, "source_page": None}


def _run_file(
    *,
    run_id: str,
    filename: str,
    sha256: str | None,
    status: str,
    warnings: list[dict],
    source_document_id: str | None,
    message: str | None = None,
) -> ImportRunFile:
    return ImportRunFile(
        id=str(uuid4()),
        run_id=run_id,
        source_document_id=source_document_id,
        statement_id=None,  # Bank files have no card statement.
        filename=filename,
        sha256=sha256,
        status=status,
        warnings_json=json.dumps(warnings),
        message=message,
    )


def _new_document(
    *, run_id: str, sha256: str, archive_key: str, filename: str, size: int,
    status: str, warnings: list[dict],
) -> SourceDocument:
    return SourceDocument(
        id=str(uuid4()),
        run_id=run_id,
        sha256=sha256,
        archive_key=archive_key,
        original_filename=filename,
        file_size_bytes=size,
        adapter_version=OFX_ADAPTER_VERSION,
        status=status,
        warnings_json=json.dumps(warnings),
        statement_id=None,
        created_at=datetime.now(UTC),
    )


def _bind_account(session: Session, bank_id: str, account_id: str) -> BankAccount:
    """Find or create the account by institution, bank ID and the full account ID."""
    account = session.scalar(
        select(BankAccount).where(
            BankAccount.institution == INSTITUTION,
            BankAccount.bank_id == bank_id,
            BankAccount.account_number == account_id,
        )
    )
    if account is None:
        digits = "".join(ch for ch in account_id if ch.isdigit()) or account_id
        last4 = digits[-4:]
        account = BankAccount(
            id=str(uuid4()),
            institution=INSTITUTION,
            bank_id=bank_id,
            account_number=account_id,
            last4=last4,
            label=f"Conta Itaú ••{last4}",
        )
        session.add(account)
        session.flush()
    return account


def _ensure_unassigned(session: Session) -> None:
    if session.get(Category, "unassigned") is None:
        session.add(Category(id="unassigned", name="Sem categoria"))
        session.flush()


def _category_id(session: Session, key: str) -> str:
    rule = session.get(MerchantCategory, key)
    if rule is not None and session.get(Category, rule.category_id) is not None:
        return rule.category_id
    return "unassigned"


def _treatment(session: Session, key: str, amount_centavos: int) -> str:
    rule = session.get(MerchantTreatment, key)
    if rule is not None:
        return rule.treatment
    return default_bank_treatment(key, amount_centavos)


def _signature(posted: date, amount_centavos: int, memo: str) -> tuple[date, int, str]:
    """What identifies a checking-account row across exports (D19).

    Itaú FITIDs are the posting date plus a per-day sequence in file order, so they shift
    when a day is exported partially or in another order. Spacing, case and accents in the
    memo are ignored; the date, signed amount and memo text must match.
    """
    return posted, amount_centavos, merchant_key(memo)


def _stored_occurrences(
    session: Session, account_id: str, parsed: OfxStatement
) -> Counter[tuple[date, int, str]]:
    """How many times each signature is already stored for this account, on the days the
    new file covers. Counting (not a set) keeps legitimate identical rows: two equal
    purchases on one day in both exports stay two rows; a later export that shows a third
    adds only the third.
    """
    days = sorted({tx.posted_date for tx in parsed.transactions if tx.posted_date})
    stored: Counter[tuple[date, int, str]] = Counter()
    for start in range(0, len(days), 500):
        for row in session.execute(
            select(
                BankTransaction.posted_date, BankTransaction.amount_centavos,
                BankTransaction.memo,
            ).where(
                BankTransaction.bank_account_id == account_id,
                BankTransaction.posted_date.in_(days[start:start + 500]),
            )
        ):
            stored[_signature(row.posted_date, row.amount_centavos, row.memo)] += 1
    return stored


def _persist(
    session: Session,
    *,
    parsed: OfxStatement,
    run_id: str,
    filename: str,
    sha256: str,
    archive_key: str,
    size: int,
) -> None:
    warnings = [w.as_dict() for w in parsed.warnings]
    account: BankAccount | None = None
    if parsed.bank_id and parsed.account_id:
        account = _bind_account(session, parsed.bank_id, parsed.account_id)

    status = "needs_review" if warnings else "accepted"
    doc = _new_document(
        run_id=run_id, sha256=sha256, archive_key=archive_key, filename=filename, size=size,
        status=status, warnings=warnings,
    )
    session.add(doc)
    session.flush()

    if account is not None and parsed.period_start and parsed.period_end:
        statement = BankStatement(
            id=str(uuid4()),
            bank_account_id=account.id,
            source_document_id=doc.id,
            raw_period_start=parsed.raw_period_start or "",
            raw_period_end=parsed.raw_period_end or "",
            period_start=parsed.period_start,
            period_end=parsed.period_end,
            ledger_balance_centavos=parsed.ledger_balance_centavos,
            balance_as_of=parsed.balance_as_of,
            status=status,
            new_row_count=0,
            duplicate_row_count=0,
        )
        session.add(statement)
        session.flush()
        if status == "accepted":
            _ensure_unassigned(session)
            new_rows = duplicates = 0
            already = _stored_occurrences(session, account.id, parsed)
            for tx in parsed.transactions:
                # The parser guarantees these on an accepted file.
                assert tx.posted_date is not None and tx.amount_centavos is not None
                signature = _signature(tx.posted_date, tx.amount_centavos, tx.memo)
                if already[signature] > 0:
                    # This occurrence is already stored from another statement (D19).
                    already[signature] -= 1
                    duplicates += 1
                    continue
                key = merchant_key(tx.memo)
                session.add(BankTransaction(
                    id=str(uuid4()),
                    bank_account_id=account.id,
                    bank_statement_id=statement.id,
                    fitid=tx.fitid,
                    trntype=tx.trntype,
                    raw_posted=tx.raw_posted,
                    posted_date=tx.posted_date,
                    month=tx.posted_date.strftime("%Y-%m"),
                    amount_centavos=tx.amount_centavos,
                    memo=tx.memo,
                    merchant_key=key,
                    category_id=_category_id(session, key),
                    treatment=_treatment(session, key, tx.amount_centavos),
                ))
                new_rows += 1
            statement.new_row_count = new_rows
            statement.duplicate_row_count = duplicates
            session.flush()

    session.add(_run_file(
        run_id=run_id, filename=filename, sha256=sha256, status=status, warnings=warnings,
        source_document_id=doc.id,
    ))


def import_ofx_bytes(
    engine: Engine,
    *,
    run_id: str,
    filename: str,
    data: bytes,
    archive_dir: Path,
) -> None:
    """Import one OFX statement's bytes into a run. Never raises for a bad file."""
    from app.imports.service import _record_failed_run_file

    if not data:
        with Session(engine) as session, session.begin():
            _record_failed_run_file(
                session, run_id=run_id, filename=filename, code="file_size_limit",
                message="OFX file is empty",
            )
        return

    sha256 = hashlib.sha256(data).hexdigest()
    with Session(engine) as session:
        existing_doc = session.scalar(select(SourceDocument).where(SourceDocument.sha256 == sha256))
    if existing_doc is not None:
        with Session(engine) as session, session.begin():
            session.add(_run_file(
                run_id=run_id, filename=filename, sha256=sha256,
                status="failed" if existing_doc.status == "failed" else "duplicate",
                warnings=json.loads(existing_doc.warnings_json),
                source_document_id=existing_doc.id,
                message="Exact duplicate of already imported document",
            ))
        return

    try:
        archive_key = store_immutable_document(archive_dir, sha256, data, "ofx")
    except Exception:
        logger.warning("Could not archive an OFX statement")
        with Session(engine) as session, session.begin():
            _record_failed_run_file(
                session, run_id=run_id, filename=filename, code="archive_error",
                message="Failed to store the OFX statement", sha256=sha256,
            )
        return

    try:
        parsed = parse_ofx_bytes(data)
    except Exception as exc:
        message = (
            "The file is not a readable OFX bank statement"
            if isinstance(exc, OfxParseError)
            else "Failed to parse OFX statement"
        )
        warnings = [_warning("parse_error", message)]
        with Session(engine) as session, session.begin():
            doc = _new_document(
                run_id=run_id, sha256=sha256, archive_key=archive_key, filename=filename,
                size=len(data), status="failed", warnings=warnings,
            )
            session.add(doc)
            session.flush()
            session.add(_run_file(
                run_id=run_id, filename=filename, sha256=sha256, status="failed",
                warnings=warnings, source_document_id=doc.id, message=message,
            ))
        return

    try:
        with Session(engine) as session, session.begin():
            _persist(
                session, parsed=parsed, run_id=run_id, filename=filename, sha256=sha256,
                archive_key=archive_key, size=len(data),
            )
    except Exception:
        logger.warning("Failed to save an OFX statement")
        with Session(engine) as session, session.begin():
            _record_failed_run_file(
                session, run_id=run_id, filename=filename, code="persist_error",
                message="Failed to save the parsed statement", sha256=sha256,
            )
        return

    match_card_payments_safely(engine)
