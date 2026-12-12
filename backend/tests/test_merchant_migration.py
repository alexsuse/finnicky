"""Synthetic checks for the merchant-category migration (FND-02)."""

from datetime import UTC, datetime

import pytest
from alembic import command
from alembic.config import Config
from sqlalchemy import text
from sqlalchemy.exc import IntegrityError

from app.finance.merchants import merchant_key
from app.storage.database import make_engine


def _config(engine) -> Config:
    config = Config("alembic.ini")
    config.attributes["engine"] = engine
    return config


def test_merchant_key_ignores_case_accents_and_spacing_only() -> None:
    assert merchant_key("  Padaria  SINTÉTICA ") == merchant_key("padaria sintetica")
    assert merchant_key("LOJA SINTETICA 01") != merchant_key("LOJA SINTETICA 02")
    assert merchant_key("PAG*LOJA SINTETICA") != merchant_key("LOJA SINTETICA")


def test_overrides_become_merchant_rules_and_constraints_survive(tmp_path) -> None:
    engine = make_engine(tmp_path / "synthetic.sqlite3")
    config = _config(engine)
    command.upgrade(config, "f2a6c1d9e4b7")
    old, new = datetime(2026, 1, 1, tzinfo=UTC), datetime(2026, 2, 1, tzinfo=UTC)
    with engine.begin() as db:
        db.execute(text("INSERT INTO accounts VALUES ('acct', 'synthetic', 'Synthetic')"))
        db.execute(text(
            "INSERT INTO categories (id, name) VALUES "
            "('unassigned', 'Sem categoria'), ('food', 'Food'), ('fun', 'Fun')"
        ))
        db.execute(text(
            "INSERT INTO statements (id, account_id, source_key, due_date, month, "
            "amount_due_centavos, previous_balance_centavos, payments_centavos, "
            "adjustments_centavos, status) VALUES "
            "('s1', 'acct', '2026-01-10', '2026-01-10', '2026-01', 0, 0, 0, 0, 'accepted')"
        ))
        rows = [
            ("t1", "Padaria Sintética", "food"),
            ("t2", "PADARIA SINTETICA", "unassigned"),
            ("t3", "padaria  sintetica", "fun"),
            ("t4", "Outra Loja Sintetica", "unassigned"),
        ]
        for index, (tx_id, description, category) in enumerate(rows):
            db.execute(
                text(
                    "INSERT INTO transactions (id, statement_id, source_row_key, raw_date, "
                    "description, amount_centavos, kind, category_id, source_page) VALUES "
                    "(:id, 's1', :row, '01/01', :description, 100, 'purchase', :category, 1)"
                ),
                {"id": tx_id, "row": f"r{index}", "description": description,
                 "category": category},
            )
        db.execute(
            text("INSERT INTO category_overrides VALUES ('t1', 'food', :when), "
                 "('t3', 'fun', :newer)"),
            {"when": old.isoformat(), "newer": new.isoformat()},
        )

    command.upgrade(config, "0d7e3b5a9c21")

    with engine.begin() as db:
        rules = db.execute(text("SELECT merchant_key, category_id FROM merchant_categories")).all()
        assert rules == [("padaria sintetica", "fun")]
        categories = dict(db.execute(text("SELECT id, category_id FROM transactions")).all())
        assert categories == {"t1": "fun", "t2": "fun", "t3": "fun", "t4": "unassigned"}
    with pytest.raises(IntegrityError), engine.begin() as db:
        db.execute(text(
            "INSERT INTO transactions (id, statement_id, source_row_key, raw_date, description, "
            "merchant_key, amount_centavos, kind, category_id, source_page) VALUES "
            "('bad', 's1', 'r9', '01/01', 'x', 'x', 100, 'refund', 'unassigned', 1)"
        ))

    command.downgrade(config, "f2a6c1d9e4b7")
    with pytest.raises(IntegrityError), engine.begin() as db:
        db.execute(text(
            "INSERT INTO transactions (id, statement_id, source_row_key, raw_date, description, "
            "amount_centavos, kind, category_id, source_page) VALUES "
            "('bad', 's1', 'r9', '01/01', 'x', 100, 'refund', 'unassigned', 1)"
        ))
    engine.dispose()
