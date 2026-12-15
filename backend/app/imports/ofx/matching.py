"""Card-bill payment matching (D15).

A checking-account debit pays a card bill when its amount equals the bill's amount due
and it posted within five days of the due date, and the pairing is unique both ways.
Ambiguous candidates are flagged for review, never guessed. Existing links are never
removed, so the matching is idempotent and independent of import order.
"""

from __future__ import annotations

import logging
from collections import defaultdict
from datetime import timedelta

from sqlalchemy import select
from sqlalchemy.engine import Engine
from sqlalchemy.orm import Session

from app.storage.models import BankStatement, BankTransaction, Statement

logger = logging.getLogger(__name__)

MATCH_WINDOW = timedelta(days=5)
AMBIGUOUS_CARD_PAYMENT = "ambiguous_card_payment"


def match_card_payments(session: Session) -> int:
    """Link unique card-bill payments among accepted rows; return the number linked."""
    linked_bills = set(
        session.scalars(
            select(BankTransaction.card_statement_id).where(
                BankTransaction.card_statement_id.is_not(None)
            )
        )
    )
    bills = [
        bill
        for bill in session.scalars(
            select(Statement).where(
                Statement.status == "accepted", Statement.amount_due_centavos > 0
            )
        )
        if bill.id not in linked_bills
    ]
    if not bills:
        return 0

    candidates_by_bill: dict[str, list[BankTransaction]] = {}
    bills_by_row: dict[str, set[str]] = defaultdict(set)
    for bill in bills:
        rows = list(
            session.scalars(
                select(BankTransaction)
                .join(BankStatement, BankStatement.id == BankTransaction.bank_statement_id)
                .where(
                    BankStatement.status == "accepted",
                    BankTransaction.card_statement_id.is_(None),
                    BankTransaction.amount_centavos == -bill.amount_due_centavos,
                    BankTransaction.posted_date >= bill.due_date - MATCH_WINDOW,
                    BankTransaction.posted_date <= bill.due_date + MATCH_WINDOW,
                )
            )
        )
        candidates_by_bill[bill.id] = rows
        for row in rows:
            bills_by_row[row.id].add(bill.id)

    linked = 0
    for bill_id, rows in candidates_by_bill.items():
        if len(rows) == 1 and len(bills_by_row[rows[0].id]) == 1:
            row = rows[0]
            row.treatment = "card_payment"  # A card payment beats any owner treatment rule.
            row.card_statement_id = bill_id
            if row.review_reason == AMBIGUOUS_CARD_PAYMENT:
                row.review_reason = None
            linked += 1
            continue
        for row in rows:
            if row.review_reason is None:
                row.review_reason = AMBIGUOUS_CARD_PAYMENT
    session.flush()
    return linked


def match_card_payments_safely(engine: Engine) -> None:
    """Run matching in its own transaction; a failure never affects the import itself."""
    try:
        with Session(engine) as session, session.begin():
            match_card_payments(session)
    except Exception:
        logger.warning("Card payment matching failed; it will run again on the next import")
