"""PROTOTYPE benchmark for docs/period-selection-study.md. SYNTHETIC generated data only.

Compares the per-month aggregation that GET /api/months and GET /api/overview/{month} do
today with the range queries of app.finance.period_prototype. Not collected by pytest.

    python -m tests.bench_period_prototype [card_rows_per_bill] [bank_rows_per_month]

Writes a throwaway SQLite file in the system temp directory and deletes it afterwards.
"""

import sys
import tempfile
import time
from datetime import UTC, date, datetime
from pathlib import Path

from alembic import command
from alembic.config import Config
from sqlalchemy import insert
from sqlalchemy.orm import Session

from app.finance.bank import combined_month, history_point
from app.finance.period_prototype import combined_period, month_range
from app.storage.database import make_engine
from app.storage.models import (
    Account,
    BankAccount,
    BankStatement,
    BankTransaction,
    Category,
    ImportRun,
    SourceDocument,
    Statement,
    Transaction,
)

MONTHS = month_range("2017-01", "2026-12")  # 120 months, the /api/months limit.
CATEGORIES = [f"synthetic-cat-{n}" for n in range(12)]


def _seed(engine, card_rows: int, bank_rows: int) -> None:
    with Session(engine) as db, db.begin():
        db.add(Account(id="acct", institution="synthetic", label="SINTETICO"))
        db.add_all(Category(id=c, name=c.upper()) for c in CATEGORIES)
        db.add(ImportRun(id="run", started_at=datetime(2026, 1, 1, tzinfo=UTC),
                         finished_at=None, status="completed"))
        db.add(BankAccount(id="ba", institution="itau", bank_id="0341",
                           account_number="0000999990", last4="9990", label="SINTETICO"))
        db.flush()
        tx, bank, stmts, bank_stmts, docs = [], [], [], [], []
        for i, month in enumerate(MONTHS):
            year, mon = map(int, month.split("-"))
            due = date(year, mon, 5)
            stmts.append(dict(id=f"s{i}", account_id="acct", source_key=f"k{i}", due_date=due,
                              month=month, amount_due_centavos=card_rows * 1000,
                              previous_balance_centavos=0, payments_centavos=0,
                              adjustments_centavos=0, status="accepted"))
            for n in range(card_rows):
                tx.append(dict(id=f"t{i}-{n}", statement_id=f"s{i}", card_id=None,
                               source_row_key=f"r{n:05}", raw_date="01/01", purchase_date=None,
                               description=f"SINTETICO LOJA {n % 200}",
                               merchant_key=f"sintetico loja {n % 200}", amount_centavos=1000,
                               source_page=1,
                               kind="purchase", category_id=CATEGORIES[n % 12]))
            docs.append(dict(id=f"d{i}", run_id="run", sha256=f"{i:064d}",
                             archive_key=f"{i}.ofx", original_filename=f"{i}.ofx",
                             file_size_bytes=1, adapter_version="synthetic", status="accepted",
                             warnings_json="[]", created_at=datetime(2026, 1, 1, tzinfo=UTC)))
            first = date(year, mon, 1)
            bank_stmts.append(dict(id=f"b{i}", bank_account_id="ba", source_document_id=f"d{i}",
                                   raw_period_start="x", raw_period_end="x", period_start=first,
                                   period_end=date(year, mon, 28), status="accepted",
                                   new_row_count=bank_rows))
            for n in range(bank_rows):
                amount = 50000 if n % 10 == 0 else -1500
                bank.append(dict(id=f"bt{i}-{n}", bank_account_id="ba", bank_statement_id=f"b{i}",
                                 fitid=f"{i}-{n}", trntype="DEBIT", raw_posted="x",
                                 posted_date=date(year, mon, 1 + n % 28), month=month,
                                 amount_centavos=amount, memo=f"SINTETICO PIX {n % 80}",
                                 merchant_key=f"sintetico pix {n % 80}",
                                 category_id=CATEGORIES[n % 12],
                                 treatment="income" if amount > 0 else "expense"))
        db.execute(insert(Statement), stmts)
        db.execute(insert(Transaction), tx)
        db.execute(insert(SourceDocument), docs)
        db.execute(insert(BankStatement), bank_stmts)
        db.execute(insert(BankTransaction), bank)


def _best(fn, repeat: int = 3) -> float:
    times = []
    for _ in range(repeat):
        start = time.perf_counter()
        fn()
        times.append(time.perf_counter() - start)
    return min(times) * 1000


def main() -> None:
    card_rows = int(sys.argv[1]) if len(sys.argv) > 1 else 250
    bank_rows = int(sys.argv[2]) if len(sys.argv) > 2 else 120
    with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as tmp:
        engine = make_engine(Path(tmp) / "bench.sqlite3")
        config = Config(str(Path(__file__).parents[1] / "alembic.ini"))
        config.attributes["engine"] = engine
        command.upgrade(config, "head")
        _seed(engine, card_rows, bank_rows)
        print(f"SYNTHETIC: {len(MONTHS)} months, {card_rows} card rows/bill, "
              f"{bank_rows} bank rows/month")
        with Session(engine) as db:
            for count in (1, 3, 12, 36, 120):
                months = MONTHS[-count:]
                per_month = _best(lambda m=months: [history_point(db, x) for x in m])
                ranged = _best(lambda m=months: combined_period(db, m[0], m[-1]))
                print(f"{count:>3} months: history_point x{count} {per_month:8.1f} ms | "
                      f"combined_period totals {ranged:7.1f} ms")
            for count in (1, 3, 12):
                months = MONTHS[-count:]
                overview = _best(lambda m=months: [combined_month(db, x) for x in m])
                timeline = _best(lambda m=months: combined_period(
                    db, m[0], m[-1], include_transactions=True))
                print(f"{count:>3} months: combined_month x{count} {overview:8.1f} ms | "
                      f"combined_period with timeline {timeline:7.1f} ms")
        engine.dispose()


if __name__ == "__main__":
    main()
