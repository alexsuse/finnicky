"""D19: the same checking-account row in different statements is stored once.

Synthetic Itaú-style files only. Itaú FITIDs are YYYYMMDD plus a per-day sequence in file
order, so these tests use that shape and make the sequence shift between exports.
"""

from collections import Counter

import pytest
from alembic import command
from alembic.config import Config
from sqlalchemy import select, text
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.imports import service
from app.storage.database import make_engine
from app.storage.models import BankStatement, BankTransaction
from tests.test_ofx_import import do_import, engine, month_totals, synthetic_ofx  # noqa: F401


def stored(engine) -> Counter:  # noqa: F811
    """Stored rows as (date, amount, memo) occurrences, independent of FITIDs."""
    with Session(engine) as db:
        return Counter(
            (r.posted_date.isoformat(), r.amount_centavos, r.memo)
            for r in db.scalars(select(BankTransaction))
        )


def statement_counts(engine, run_file):  # noqa: F811
    with Session(engine) as db:
        st = db.scalars(select(BankStatement).where(
            BankStatement.source_document_id == run_file.source_document_id)).one()
        return st.new_row_count, st.duplicate_row_count


# Exported in the middle of 10/12: only the first two rows of that day exist yet.
EARLY = synthetic_ofx([
    ("20261201001", "20261201", "-10.00", "SINTETICO CAFE EXEMPLO"),
    ("20261210001", "20261210", "-10.00", "SINTETICO CAFE EXEMPLO"),
    ("20261210002", "20261210", "-50.00", "SINTETICO PIX LOJA EXEMPLO"),
], start="20261201", end="20261210")

# Exported later: a row posted earlier on 10/12 shifts the sequence of the same rows.
LATER = synthetic_ofx([
    ("20261210001", "20261210", "-7.00", "SINTETICO TARIFA EXEMPLO"),
    ("20261210002", "20261210", "-10.00", "SINTETICO CAFE EXEMPLO"),
    ("20261210003", "20261210", "-50.00", "SINTETICO PIX LOJA EXEMPLO"),
    ("20261210004", "20261210", "-3.00", "SINTETICO PADARIA EXEMPLO"),
    ("20261215001", "20261215", "100.00", "SINTETICO PIX RECEBIDO EXEMPLO"),
], start="20261210", end="20261220")


def test_shifted_fitids_do_not_duplicate_or_block(engine, do_import) -> None:  # noqa: F811
    assert do_import(EARLY, "early.ofx").status == "accepted"
    later = do_import(LATER, "later.ofx")
    # Same FITID, different row is expected with Itaú; it no longer sends the file to review.
    assert later.status == "accepted"
    assert statement_counts(engine, later) == (3, 2)
    assert stored(engine) == Counter({
        ("2026-12-01", -1000, "SINTETICO CAFE EXEMPLO"): 1,
        ("2026-12-10", -1000, "SINTETICO CAFE EXEMPLO"): 1,
        ("2026-12-10", -5000, "SINTETICO PIX LOJA EXEMPLO"): 1,
        ("2026-12-10", -700, "SINTETICO TARIFA EXEMPLO"): 1,
        ("2026-12-10", -300, "SINTETICO PADARIA EXEMPLO"): 1,
        ("2026-12-15", 10000, "SINTETICO PIX RECEBIDO EXEMPLO"): 1,
    })
    # Independent expectation: 10+10+50+7+3 spent, 100 received.
    totals = month_totals(engine, "2026-12")
    assert (totals["expense_centavos"], totals["income_centavos"]) == (8000, 10000)


def test_order_of_import_does_not_matter(engine, do_import) -> None:  # noqa: F811
    do_import(LATER, "later.ofx")
    early = do_import(EARLY, "early.ofx")
    assert statement_counts(engine, early) == (1, 2)  # only 01/12 is new
    assert sum(stored(engine).values()) == 6


def test_identical_rows_on_one_day_are_kept_and_counted(engine, do_import) -> None:  # noqa: F811
    two = [
        ("20261203001", "20261203", "-150.00", "SINTETICO PIX MERCADO EXEMPLO"),
        ("20261203002", "20261203", "-150.00", "SINTETICO PIX MERCADO EXEMPLO"),
    ]
    do_import(synthetic_ofx(two, start="20261201", end="20261203"), "a.ofx")
    # Another export of the same day with both purchases: nothing new.
    again = do_import(synthetic_ofx(
        [("20261202001", "20261202", "-1.00", "SINTETICO OUTRO"), *two],
        start="20261202", end="20261204"), "b.ofx")
    assert statement_counts(engine, again) == (1, 2)
    # A later export shows a third identical purchase that day: exactly one more row.
    three = do_import(synthetic_ofx(
        [*two, ("20261203003", "20261203", "-150.00", "SINTETICO PIX MERCADO EXEMPLO")],
        start="20261203", end="20261205"), "c.ofx")
    assert statement_counts(engine, three) == (1, 2)
    assert stored(engine)[("2026-12-03", -15000, "SINTETICO PIX MERCADO EXEMPLO")] == 3


def test_reordered_export_and_memo_spacing_are_the_same_rows(engine, do_import) -> None:  # noqa: F811
    do_import(EARLY, "early.ofx")
    reordered = do_import(synthetic_ofx([
        ("20261210001", "20261210", "-50.00", "Sintetico  PIX loja exemplo"),
        ("20261210002", "20261210", "-10.00", "SINTETICO CAFE EXEMPLO"),
    ], start="20261210", end="20261211"), "reordered.ofx")
    assert statement_counts(engine, reordered) == (0, 2)
    assert sum(stored(engine).values()) == 3


@pytest.mark.parametrize("row", [
    ("20261210009", "20261210", "-10.01", "SINTETICO CAFE EXEMPLO"),  # other amount
    ("20261210009", "20261210", "10.00", "SINTETICO CAFE EXEMPLO"),   # credit, not debit
    ("20261211009", "20261211", "-10.00", "SINTETICO CAFE EXEMPLO"),  # other day
    ("20261210009", "20261210", "-10.00", "SINTETICO CAFE OUTRO"),    # other memo
])
def test_different_rows_are_not_mistaken_for_duplicates(engine, do_import, row) -> None:  # noqa: F811
    do_import(EARLY, "early.ofx")
    run_file = do_import(synthetic_ofx([row], start="20261210", end="20261212"), "x.ofx")
    assert statement_counts(engine, run_file) == (1, 0)


def test_same_row_in_another_account_is_not_a_duplicate(engine, do_import) -> None:  # noqa: F811
    do_import(EARLY, "early.ofx")
    other = do_import(synthetic_ofx([
        ("20261210001", "20261210", "-10.00", "SINTETICO CAFE EXEMPLO"),
    ], acct="0000888880", start="20261210", end="20261211"), "other.ofx")
    assert statement_counts(engine, other) == (1, 0)


def test_migration_drops_fitid_uniqueness_and_keeps_checks(tmp_path) -> None:
    engine = make_engine(tmp_path / "d19.sqlite3")  # noqa: F811
    config = Config("alembic.ini")
    config.attributes["engine"] = engine
    command.upgrade(config, "7b1d4f6a2c90")
    run_id = service.start_import_run(engine)
    service.import_document_bytes(engine, run_id=run_id, filename="early.ofx", data=EARLY,
                                  archive_dir=tmp_path / "archive")
    service.finish_import_run(engine, run_id)
    command.upgrade(config, "head")
    insert = (
        "INSERT INTO bank_transactions (id, bank_account_id, bank_statement_id, fitid, "
        "trntype, raw_posted, posted_date, month, amount_centavos, memo, merchant_key, "
        "category_id, treatment) SELECT :id, bank_account_id, bank_statement_id, fitid, "
        "trntype, raw_posted, posted_date, month, :amount, 'SINTETICO B', 'sintetico b', "
        "category_id, :treatment FROM bank_transactions WHERE fitid = '20261210001'")
    with engine.begin() as db:
        assert db.execute(text("SELECT count(*) FROM bank_transactions")).scalar() == 3
        db.execute(text(insert), {"id": "t2", "amount": -500, "treatment": "expense"})
    for amount, treatment in [(-1, "spending"), (500, "card_payment")]:
        with pytest.raises(IntegrityError), engine.begin() as db:
            db.execute(text(insert), {"id": "t3", "amount": amount, "treatment": treatment})
    with engine.begin() as db:
        db.execute(text("DELETE FROM bank_transactions WHERE id = 't2'"))
    command.downgrade(config, "7b1d4f6a2c90")
    with engine.begin() as db:
        assert db.execute(text("SELECT count(*) FROM bank_transactions")).scalar() == 3
    engine.dispose()
