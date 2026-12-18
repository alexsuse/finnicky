"""RPT-02: checking-account month, combined month and merchant categorization.

SYNTHETIC data only. Bank rows mirror the OFX section of fixtures/synthetic/README.md and
are seeded through the ORM (no OFX importer). The card side is the synthetic demo ledger,
whose 2026-12 bill matches layout-exercise.pdf (due 2026-12-05, amount due 43200,
spending 41200). Expected totals come from expected-bank.json and hand calculations.
"""

import json
from datetime import UTC, date, datetime
from pathlib import Path

import pytest
from alembic import command
from alembic.config import Config
from fastapi.testclient import TestClient
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.auth.cli import set_owner_password
from app.finance.merchants import merchant_key
from app.finance.treatments import default_bank_treatment
from app.main import create_app
from app.seed_demo import seed
from app.storage.database import make_engine
from app.storage.models import (
    BankAccount,
    BankStatement,
    BankTransaction,
    ImportRun,
    MerchantCategory,
    MerchantTreatment,
    SourceDocument,
    Statement,
    Transaction,
)

FIXTURES = Path(__file__).parent / "fixtures" / "synthetic"
EXPECTED = json.loads((FIXTURES / "expected-bank.json").read_text(encoding="utf-8"))
PASSWORD = "synthetic-rpt02-test-password"
TOTAL_KEYS = ("income_centavos", "expense_centavos", "transfer_centavos",
              "card_payment_centavos", "net_centavos")

# (fitid suffix, posted date, signed centavos, memo) from the synthetic OFX main file.
BANK_ROWS = [
    (1, date(2026, 11, 2), 500000, "SINTETICO SALARIO EMPRESA EXEMPLO"),
    (2, date(2026, 11, 3), -15000, "SINTETICO PIX MERCADO EXEMPLO"),
    (3, date(2026, 11, 3), -15000, "SINTETICO PIX MERCADO EXEMPLO"),
    (4, date(2026, 11, 10), -100000, "SINTETICO APLICACAO CDB"),
    (5, date(2026, 11, 20), -43200, "SINTETICO PAG BOLETO ALUGUEL"),
    (6, date(2026, 11, 28), 2550, "SINTETICO REND PAGO APLIC"),
    (7, date(2026, 12, 4), -43200, "SINTETICO DEB AUTOMATICO"),
    (8, date(2026, 12, 10), -8990, "SINTETICO PIX FARMACIA EXEMPLO"),
    (9, date(2026, 12, 15), 2000, "SINTETICO ESTORNO FARMACIA EXEMPLO"),
    (10, date(2026, 12, 20), 30000, "SINTETICO RESGATE CDB"),
]
CARD_PAYMENT_FITID = EXPECTED["card_payment"]["fitid"]


def _fitid(n: int) -> str:
    return f"9{n:010d}"


def add_bank_row(db: Session, n: int, posted: date, amount: int, memo: str, *,
                 statement_id: str = "bs-main", treatment: str | None = None,
                 card_statement_id: str | None = None) -> None:
    db.add(BankTransaction(
        id=f"bt-{n}", bank_account_id="ba-synthetic", bank_statement_id=statement_id,
        fitid=_fitid(n), trntype="CREDIT" if amount > 0 else "DEBIT",
        raw_posted=posted.strftime("%Y%m%d120000[-03:EST]"), posted_date=posted,
        month=posted.strftime("%Y-%m"), amount_centavos=amount, memo=memo,
        merchant_key=merchant_key(memo), category_id="unassigned",
        treatment=treatment or default_bank_treatment(merchant_key(memo), amount),
        card_statement_id=card_statement_id,
    ))


def _source_document(db: Session, doc_id: str, digit: str) -> None:
    db.add(SourceDocument(
        id=doc_id, run_id="run-synthetic", sha256=digit * 64, archive_key=f"{digit * 64}.ofx",
        original_filename=f"{doc_id}.ofx", file_size_bytes=1, adapter_version="synthetic",
        status="accepted", warnings_json="[]", created_at=datetime(2026, 12, 31, tzinfo=UTC),
    ))


def seed_bank(engine, *, with_card_payment: bool = True) -> None:
    acct = EXPECTED["account"]
    period = [date.fromisoformat(d) for d in EXPECTED["main_file"]["period"]]
    with Session(engine) as db, db.begin():
        db.add(ImportRun(id="run-synthetic", started_at=datetime(2026, 12, 31, tzinfo=UTC),
                         finished_at=None, status="completed"))
        db.add(BankAccount(id="ba-synthetic", institution="itau", bank_id=acct["bank_id"],
                           account_number=acct["account_number"], last4=acct["last4"],
                           label="Conta sintetica"))
        _source_document(db, "doc-main", "a")
        db.flush()
        db.add(BankStatement(
            id="bs-main", bank_account_id="ba-synthetic", source_document_id="doc-main",
            raw_period_start="20261101000000[-03:EST]", raw_period_end="20261231000000[-03:EST]",
            period_start=period[0], period_end=period[1],
            ledger_balance_centavos=EXPECTED["main_file"]["ledger_balance_centavos"],
            balance_as_of=date.fromisoformat(EXPECTED["main_file"]["balance_as_of"]),
            status="accepted", new_row_count=10,
        ))
        db.flush()
        for n, posted, amount, memo in BANK_ROWS:
            is_payment = with_card_payment and _fitid(n) == CARD_PAYMENT_FITID
            add_bank_row(db, n, posted, amount, memo,
                         treatment="card_payment" if is_payment else None,
                         card_statement_id="dec" if is_payment else None)


@pytest.fixture
def engine(tmp_path):
    engine = make_engine(tmp_path / "rpt02.sqlite3")
    config = Config(str(Path(__file__).parents[1] / "alembic.ini"))
    config.attributes["engine"] = engine
    command.upgrade(config, "head")
    seed(engine)  # Synthetic card ledger (Oct and Dec bills, a needs_review Nov bill).
    with Session(engine) as db:
        set_owner_password(db, PASSWORD)
    yield engine
    engine.dispose()


@pytest.fixture
def client(engine):
    seed_bank(engine)
    client = TestClient(create_app(engine))
    resp = client.post("/api/auth/login", json={"password": PASSWORD})
    assert resp.status_code == 200
    client.headers["X-CSRF-Token"] = resp.json()["csrf_token"]
    return client


def _totals(body: dict) -> dict:
    return {key: body[key] for key in TOTAL_KEYS}


def _categories(body: dict) -> dict:
    return {c["id"]: c["amount_centavos"] for c in body["categories"]}


def _classify(client, **body):
    return client.post("/api/merchant-classifications", json=body)


# --- Bank month ---


def test_november_bank_month_default_treatment(client):
    body = client.get("/api/bank/months/2026-11").json()
    assert _totals(body) == EXPECTED["months_default_treatment"]["2026-11"]
    assert body["filters_applied"] is False
    assert len(body["transactions"]) == 6
    # The two identical PIX rows are both kept; ordered by posted date then id.
    assert [t["id"] for t in body["transactions"]] == [
        "bt-1", "bt-2", "bt-3", "bt-4", "bt-5", "bt-6"]
    assert body["categories"] == [
        {"id": "unassigned", "label": "Sem categoria", "amount_centavos": 73200}]
    [statement] = body["statements"]
    assert statement["account_last4"] == "9990"
    assert statement["ledger_balance_centavos"] == 609160
    rent = next(t for t in body["transactions"] if t["id"] == "bt-5")
    assert rent["treatment"] == "expense" and rent["card_statement_id"] is None


def test_december_bank_month_with_card_payment(client):
    body = client.get("/api/bank/months/2026-12").json()
    assert _totals(body) == EXPECTED["months_default_treatment"]["2026-12_with_card_bill"]
    payment = next(t for t in body["transactions"] if t["treatment"] == "card_payment")
    assert payment["amount_centavos"] == EXPECTED["card_payment"]["amount_centavos"]
    assert payment["card_statement_id"] == "dec"
    assert payment["card_statement_month"] == "2026-12"
    assert body["categories"] == [
        {"id": "unassigned", "label": "Sem categoria", "amount_centavos": 8990}]


def test_december_bank_month_without_card_bill_link(engine):
    seed_bank(engine, with_card_payment=False)
    client = TestClient(create_app(engine))
    client.post("/api/auth/login", json={"password": PASSWORD})
    body = client.get("/api/bank/months/2026-12").json()
    assert _totals(body) == EXPECTED["months_default_treatment"]["2026-12_without_card_bill"]


def test_filters_narrow_transactions_not_totals(client):
    full = client.get("/api/bank/months/2026-11").json()
    income = client.get("/api/bank/months/2026-11", params={"treatment": "income"}).json()
    assert income["filters_applied"] is True
    assert [t["id"] for t in income["transactions"]] == ["bt-1"]
    assert _totals(income) == _totals(full)
    assert income["categories"] == full["categories"]

    none = client.get("/api/bank/months/2026-11", params={"category_id": "groceries"}).json()
    assert none["filters_applied"] is True and none["transactions"] == []
    assert _totals(none) == _totals(full)

    both = client.get("/api/bank/months/2026-11",
                      params={"category_id": "unassigned", "treatment": "expense"}).json()
    assert len(both["transactions"]) == 3


def test_uncovered_and_invalid_months(client):
    assert client.get("/api/bank/months/2027-01").status_code == 404
    assert client.get("/api/bank/months/2026-10").status_code == 404
    assert client.get("/api/bank/months/2026-13").status_code == 422
    assert client.get("/api/bank/months/2026-1").status_code == 422
    assert client.get("/api/bank/months/2026-11", params={"treatment": "bogus"}).status_code == 422
    assert client.get("/api/overview/2027-01").status_code == 404
    assert client.get("/api/overview/26-12").status_code == 422


def test_needs_review_statement_rows_do_not_count(engine):
    seed_bank(engine)
    with Session(engine) as db, db.begin():
        _source_document(db, "doc-review", "b")
        db.flush()
        db.add(BankStatement(
            id="bs-review", bank_account_id="ba-synthetic", source_document_id="doc-review",
            raw_period_start="20270101", raw_period_end="20270131",
            period_start=date(2027, 1, 1), period_end=date(2027, 1, 31), status="needs_review",
        ))
        db.flush()
        add_bank_row(db, 11, date(2027, 1, 5), -6000, "SINTETICO REVISAO",
                     statement_id="bs-review")
        add_bank_row(db, 12, date(2026, 12, 30), -7000, "SINTETICO REVISAO",
                     statement_id="bs-review")
    client = TestClient(create_app(engine))
    client.post("/api/auth/login", json={"password": PASSWORD})
    assert client.get("/api/bank/months/2027-01").status_code == 404
    dec = client.get("/api/bank/months/2026-12").json()
    assert dec["expense_centavos"] == 8990
    queue = client.get("/api/categorization/merchants", params={"status": "all"}).json()
    assert "sintetico revisao" not in {m["merchant_key"] for m in queue["merchants"]}


# --- Combined month ---


def test_combined_december_with_card_bill(client):
    body = client.get("/api/overview/2026-12").json()
    expected = EXPECTED["combined_2026-12_with_card_bill"]
    assert body["card_available"] is True and body["bank_available"] is True
    assert body["card_spending_centavos"] == expected["card_spending_centavos"]
    assert body["bank_expense_centavos"] == expected["bank_expense_centavos"]
    assert body["spending_centavos"] == expected["spending_centavos"]
    assert body["income_centavos"] == expected["income_centavos"]
    assert body["bank_income_centavos"] == expected["income_centavos"]
    assert body["net_centavos"] == expected["net_centavos"]
    assert body["card_amount_due_centavos"] == 43200
    assert body["card_payments"] == [{
        "card_statement_id": "dec", "card_month": "2026-12", "amount_due_centavos": 43200,
        "paid_centavos": 43200, "paid_on": "2026-12-04",
    }]
    # Card categories (expected.json december) plus the bank pharmacy expense.
    assert _categories(body) == {"groceries": 8000, "transport": 6000, "shopping": 6000,
                                 "services": 20000, "tax": 700, "fees": 500,
                                 "unassigned": 8990}
    # 7 card merchants on the December bill + pharmacy, pharmacy refund, CDB redemption.
    assert body["unreviewed_merchants"] == 10


def test_combined_month_with_one_part_missing(client):
    nov = client.get("/api/overview/2026-11").json()  # Nov card bill needs review.
    assert nov["card_available"] is False and nov["card_spending_centavos"] is None
    assert nov["card_amount_due_centavos"] is None
    assert nov["spending_centavos"] == 73200
    assert nov["income_centavos"] == 500000 and nov["net_centavos"] == 426800
    assert nov["card_payments"] == []

    oct_ = client.get("/api/overview/2026-10").json()  # No bank statement covers October.
    assert oct_["bank_available"] is False
    assert oct_["bank_expense_centavos"] is None and oct_["bank_income_centavos"] is None
    assert oct_["spending_centavos"] == 10000 and oct_["income_centavos"] == 0
    assert oct_["net_centavos"] == -10000
    assert oct_["unreviewed_merchants"] == 2


def test_unreviewed_merchants_drop_after_rules(client):
    assert _classify(client, merchant_key="sintetico resgate cdb",
                     treatment="transfer").status_code == 200
    assert _classify(client, merchant_key="mercado exemplo",
                     category_id="groceries").status_code == 200
    assert client.get("/api/overview/2026-12").json()["unreviewed_merchants"] == 8


# --- Categorization queue ---

ALL_ORDER = [
    "sintetico salario empresa exemplo",   # 500000
    "sintetico aplicacao cdb",             # 100000
    "sintetico pag boleto aluguel",        # 43200
    "sintetico pix mercado exemplo",       # 30000 (two rows)
    "sintetico resgate cdb",               # 30000
    "servico internacional exemplo",       # 20000
    "mercado exemplo",                     # 8000 + 10000
    "sintetico pix farmacia exemplo",      # 8990
    "transporte exemplo",                  # 2000 + 6000
    "loja exemplo",                        # 3000 + 3000
    "sintetico rend pago aplic",           # 2550
    "estorno mercado exemplo",             # |-2000|
    "sintetico estorno farmacia exemplo",  # 2000
    "iof internacional",                   # 700
    "tarifa da conta",                     # 500
]


def test_queue_order_counts_and_summaries(client):
    body = client.get("/api/categorization/merchants", params={"status": "all",
                                                               "limit": 500}).json()
    assert [m["merchant_key"] for m in body["merchants"]] == ALL_ORDER
    assert body["pending_count"] == 15 and body["reviewed_count"] == 0
    by_key = {m["merchant_key"]: m for m in body["merchants"]}
    # The card-payment row is not a merchant to categorize.
    assert "sintetico deb automatico" not in by_key
    pix = by_key["sintetico pix mercado exemplo"]
    assert pix["transaction_count"] == 2 and pix["total_centavos"] == 30000
    assert pix["sources"] == ["bank"] and pix["treatment"] == "expense"
    assert pix["category_id"] == "unassigned" and pix["category"] == "Sem categoria"
    assert by_key["sintetico salario empresa exemplo"]["treatment"] == "income"
    mercado = by_key["mercado exemplo"]
    assert mercado["sources"] == ["card"] and mercado["treatment"] is None
    assert mercado["category_id"] == "groceries" and mercado["description"] == "Mercado Exemplo"
    assert all(m["reviewed"] is False for m in body["merchants"])

    limited = client.get("/api/categorization/merchants", params={"limit": 3}).json()
    assert [m["merchant_key"] for m in limited["merchants"]] == ALL_ORDER[:3]
    assert limited["pending_count"] == 15


def test_queue_pending_excludes_reviewed(client):
    _classify(client, merchant_key="sintetico aplicacao cdb", treatment="transfer")
    _classify(client, merchant_key="mercado exemplo", category_id="shopping")
    pending = client.get("/api/categorization/merchants").json()
    assert pending["pending_count"] == 13 and pending["reviewed_count"] == 2
    keys = [m["merchant_key"] for m in pending["merchants"]]
    assert keys == [k for k in ALL_ORDER if k not in {"sintetico aplicacao cdb",
                                                      "mercado exemplo"}]
    all_ = client.get("/api/categorization/merchants", params={"status": "all"}).json()
    by_key = {m["merchant_key"]: m for m in all_["merchants"]}
    assert by_key["sintetico aplicacao cdb"]["reviewed"] is True
    assert by_key["sintetico aplicacao cdb"]["treatment"] == "transfer"
    assert by_key["mercado exemplo"]["reviewed"] is True
    assert by_key["mercado exemplo"]["category_id"] == "shopping"
    assert client.get("/api/categorization/merchants",
                      params={"status": "other"}).status_code == 422
    assert client.get("/api/categorization/merchants", params={"limit": 0}).status_code == 422


# --- Merchant classification ---


def test_classify_bank_merchant_as_transfer(client, engine):
    resp = _classify(client, merchant_key="sintetico pix mercado exemplo", treatment="transfer")
    assert resp.status_code == 200
    assert resp.json() == {
        "merchant_key": "sintetico pix mercado exemplo", "category_id": "unassigned",
        "treatment": "transfer", "affected_card_transactions": 0,
        "affected_bank_transactions": 2,
        "merchants_updated": 1,
    }
    nov = client.get("/api/bank/months/2026-11").json()
    assert nov["expense_centavos"] == 73200 - 30000
    assert nov["transfer_centavos"] == 102550 + 30000
    assert nov["income_centavos"] == 500000
    assert nov["net_centavos"] == 500000 - 43200

    # A credit merchant moves out of income.
    _classify(client, merchant_key="sintetico estorno farmacia exemplo", treatment="transfer")
    dec = client.get("/api/bank/months/2026-12").json()
    assert dec["income_centavos"] == 0
    assert dec["transfer_centavos"] == 30000 + 2000
    assert dec["card_payment_centavos"] == 43200

    # The owner can override the investment default (D17).
    _classify(client, merchant_key="sintetico resgate cdb", treatment="income")
    dec = client.get("/api/bank/months/2026-12").json()
    assert dec["income_centavos"] == 30000 and dec["transfer_centavos"] == 2000

    # Card-payment rows are never retreated, even when their merchant gets a rule.
    resp = _classify(client, merchant_key="sintetico deb automatico", treatment="expense")
    assert resp.status_code == 200
    assert resp.json()["affected_bank_transactions"] == 0
    with Session(engine) as db:
        payment = db.get(BankTransaction, "bt-7")
        assert payment.treatment == "card_payment" and payment.card_statement_id == "dec"
        assert db.get(MerchantTreatment, "sintetico pix mercado exemplo").treatment == "transfer"
    dec = client.get("/api/bank/months/2026-12").json()
    assert dec["card_payment_centavos"] == 43200 and dec["expense_centavos"] == 8990


def test_classify_category_merchant_wide_across_card_and_bank(client, engine):
    # A SYNTHETIC bank row for a merchant that also appears on the card (d3, d4).
    with Session(engine) as db, db.begin():
        add_bank_row(db, 20, date(2026, 12, 11), -5000, "  LOJA  Exemplo")
    card_before = client.get("/api/months/2026-12").json()

    resp = _classify(client, merchant_key="loja exemplo", category_id="groceries")
    assert resp.status_code == 200
    assert resp.json() == {
        "merchant_key": "loja exemplo", "category_id": "groceries", "treatment": "expense",
        "affected_card_transactions": 2, "affected_bank_transactions": 1,
        "merchants_updated": 1,
    }
    with Session(engine) as db:
        assert db.get(MerchantCategory, "loja exemplo").category_id == "groceries"
        assert db.get(BankTransaction, "bt-20").category_id == "groceries"
        assert set(db.scalars(select(Transaction.category_id)
                              .where(Transaction.merchant_key == "loja exemplo"))) == {
            "groceries"}

    card_after = client.get("/api/months/2026-12").json()
    assert card_after["spending_centavos"] == card_before["spending_centavos"] == 41200
    assert card_after["statement_amount_due_centavos"] == 43200
    assert _categories(card_after)["groceries"] == 8000 + 6000
    assert "shopping" not in _categories(card_after)
    bank = client.get("/api/bank/months/2026-12").json()
    assert bank["expense_centavos"] == 8990 + 5000
    assert _categories(bank) == {"unassigned": 8990, "groceries": 5000}
    combined = client.get("/api/overview/2026-12").json()
    assert combined["spending_centavos"] == 41200 + 8990 + 5000
    assert _categories(combined)["groceries"] == 8000 + 6000 + 5000

    # Category and treatment together; the treatment keeps the existing category rule.
    resp = _classify(client, merchant_key="loja exemplo", treatment="transfer")
    assert resp.json()["category_id"] == "groceries"
    assert resp.json()["affected_card_transactions"] == 0
    assert resp.json()["affected_bank_transactions"] == 1
    both = _classify(client, merchant_key="sintetico pix mercado exemplo",
                     category_id="groceries", treatment="expense").json()
    assert both["affected_bank_transactions"] == 2
    assert both["category_id"] == "groceries" and both["treatment"] == "expense"


def test_classification_validation(client, engine):
    assert _classify(client, merchant_key="mercado exemplo").status_code == 422
    assert _classify(client, merchant_key="", category_id="groceries").status_code == 422
    assert _classify(client, merchant_key="mercado exemplo",
                     treatment="card_payment").status_code == 422
    assert _classify(client, merchant_key="mercado exemplo",
                     category_id="no-such-category").status_code == 404
    assert _classify(client, merchant_key="sintetico inexistente",
                     category_id="groceries").status_code == 404
    # Treatment on a card-only merchant.
    assert _classify(client, merchant_key="mercado exemplo",
                     treatment="transfer").status_code == 422
    with Session(engine) as db:
        assert db.scalars(select(MerchantCategory)).all() == []
        assert db.scalars(select(MerchantTreatment)).all() == []


def test_auth_required(engine):
    seed_bank(engine)
    client = TestClient(create_app(engine))
    for path in ("/api/bank/months/2026-12", "/api/overview/2026-12",
                 "/api/categorization/merchants"):
        assert client.get(path).status_code == 401
    body = {"merchant_key": "sintetico aplicacao cdb", "treatment": "transfer"}
    assert client.post("/api/merchant-classifications", json=body).status_code == 401
    client.post("/api/auth/login", json={"password": PASSWORD})
    assert client.post("/api/merchant-classifications", json=body).status_code == 403
    with Session(engine) as db:
        assert db.get(BankTransaction, "bt-4").treatment == "transfer"


# --- Merchant transaction preview ---


def test_merchant_transactions_preview_lists_card_and_bank_rows(client, engine):
    with Session(engine) as db, db.begin():
        add_bank_row(db, 20, date(2026, 12, 11), -5000, "  LOJA  Exemplo")
    resp = client.post("/api/merchant-transactions", json={"merchant_key": "loja exemplo"})
    assert resp.status_code == 200
    body = resp.json()
    assert body["merchant_key"] == "loja exemplo" and body["total_count"] == 3
    # Newest first; undated installments sort at the start of their bill month.
    assert [(t["id"], t["source"]) for t in body["transactions"]] == [
        ("bt-20", "bank"), ("d4", "card"), ("d3", "card")]
    bank, card, _ = body["transactions"]
    assert bank["occurred_on"] == "2026-12-11" and bank["report_month"] == "2026-12"
    assert bank["amount_centavos"] == -5000 and bank["treatment"] == "expense"
    assert bank["last4"] == "9990" and bank["in_reports"] is True
    assert card["occurred_on"] is None and card["raw_date"] == "01/10"
    assert card["report_month"] == "2026-12" and card["amount_centavos"] == 3000
    assert (card["installment_current"], card["installment_total"]) == (2, 3)
    assert card["treatment"] is None and card["category_id"] == "shopping"
    assert card["last4"] == "1001" and card["in_reports"] is True

    limited = client.post("/api/merchant-transactions",
                          json={"merchant_key": "loja exemplo", "limit": 1}).json()
    assert limited["total_count"] == 3 and len(limited["transactions"]) == 1


def test_merchant_transactions_preview_errors(client):
    assert client.post("/api/merchant-transactions",
                       json={"merchant_key": "sem lancamentos"}).status_code == 404
    assert client.post("/api/merchant-transactions", json={"merchant_key": ""}).status_code == 422
    del client.headers["X-CSRF-Token"]
    assert client.post("/api/merchant-transactions",
                       json={"merchant_key": "loja exemplo"}).status_code == 403


def test_combined_month_interleaves_due_bill_and_bank_rows(client):
    """Order, signs and effects specified by hand from the synthetic ledger and OFX rows."""
    rows = client.get("/api/overview/2026-12").json()["transactions"]
    assert [(r["id"], r["occurred_on"], r["amount_centavos"], r["effect"]) for r in rows] == [
        ("d1", "2026-11-03", -10000, "spending"),
        ("d2", "2026-11-04", -6000, "spending"),
        ("d5", "2026-11-10", 2000, "spending"),  # Card refund reduces spending.
        ("d6", "2026-11-12", -20000, "spending"),
        ("d7", "2026-11-12", -700, "spending"),  # IOF.
        ("d8", "2026-11-28", -500, "spending"),  # Fee without a card.
        ("bt-7", "2026-12-04", -43200, "excluded"),  # Pays the December bill (D14).
        ("bt-8", "2026-12-10", -8990, "spending"),
        ("bt-9", "2026-12-15", 2000, "income"),
        ("bt-10", "2026-12-20", 30000, "excluded"),  # CDB redemption is a transfer (D17).
        ("d3", None, -3000, "spending"),  # Installments: no year printed, so no date.
        ("d4", None, -3000, "spending"),
    ]
    by_id = {r["id"]: r for r in rows}
    assert by_id["d3"]["raw_date"] == "01/10"
    assert by_id["bt-7"]["treatment"] == "card_payment"
    assert by_id["bt-7"]["card_statement_month"] == "2026-12"
    assert (by_id["d7"]["source"], by_id["d7"]["card_kind"], by_id["d7"]["treatment"]) == (
        "card", "iof", None)
    assert (by_id["bt-8"]["source"], by_id["bt-8"]["cardholder"]) == ("bank", None)

    expected = EXPECTED["combined_2026-12_with_card_bill"]
    spending = -sum(r["amount_centavos"] for r in rows if r["effect"] == "spending")
    income = sum(r["amount_centavos"] for r in rows if r["effect"] == "income")
    assert (spending, income) == (expected["spending_centavos"], expected["income_centavos"])


def test_combined_month_lists_only_the_available_source(client):
    oct_ = client.get("/api/overview/2026-10").json()  # Card bill only.
    assert oct_["transactions"] and {r["source"] for r in oct_["transactions"]} == {"card"}
    nov = client.get("/api/overview/2026-11").json()  # The November bill needs review.
    assert {r["source"] for r in nov["transactions"]} == {"bank"}
    assert -sum(r["amount_centavos"] for r in nov["transactions"]
                if r["effect"] == "spending") == nov["spending_centavos"]


# --- Monthly history with checking-account rows ---
#
# Hand-calculated from ledger.json (card bills by due month) and the OFX rows above (bank
# rows by posting month, default treatments):
# - 2026-10: card bill o1 80.00 + o2 20.00 = 100.00; no statement covers October.
# - 2026-11: card bill needs review (missing); bank expense 150 + 150 + 432 = 732.00,
#   income 5000.00 (the 25.50 yield is a transfer); net 5000.00 - 732.00 = 4268.00.
# - 2026-12: card 412.00 + bank 89.90 = 501.90; income 20.00; net -481.90. The 432.00
#   debit pays the December bill, so it is not spending.
# - 2027-01: neither source.

HISTORY_TOTAL_KEYS = (
    "status", "spending_centavos", "bank_status", "bank_expense_centavos",
    "bank_income_centavos", "combined_status", "combined_spending_centavos",
    "income_centavos", "net_centavos",
)


def _history(client, start="2026-10", end="2027-01") -> dict:
    resp = client.get("/api/months", params={"from_month": start, "to_month": end})
    assert resp.status_code == 200
    return {point["month"]: point for point in resp.json()["months"]}


def _point_totals(point: dict) -> tuple:
    return tuple(point[key] for key in HISTORY_TOTAL_KEYS)


def _combined_categories(point: dict) -> dict:
    return {c["id"]: c["amount_centavos"] for c in point["combined_categories"]}


def test_history_combines_card_bills_and_bank_rows(client):
    months = _history(client)
    assert list(months) == ["2026-10", "2026-11", "2026-12", "2027-01"]
    assert _point_totals(months["2026-10"]) == (
        "available", 10000, "missing", None, None, "partial", 10000, 0, -10000)
    assert _point_totals(months["2026-11"]) == (
        "missing", None, "available", 73200, 500000, "partial", 73200, 500000, 426800)
    combined = EXPECTED["combined_2026-12_with_card_bill"]
    assert _point_totals(months["2026-12"]) == (
        "available", combined["card_spending_centavos"], "available",
        combined["bank_expense_centavos"], combined["income_centavos"], "complete",
        combined["spending_centavos"], combined["income_centavos"], combined["net_centavos"])
    assert _point_totals(months["2027-01"]) == (
        "missing", None, "missing", None, None, "missing", None, None, None)

    assert _combined_categories(months["2026-10"]) == {"groceries": 8000, "transport": 2000}
    assert _combined_categories(months["2026-11"]) == {"unassigned": 73200}
    assert _combined_categories(months["2026-12"]) == {
        "groceries": 8000, "transport": 6000, "shopping": 6000, "services": 20000,
        "tax": 700, "fees": 500, "unassigned": 8990}
    assert months["2027-01"]["combined_categories"] == []

    # Card-only fields keep their meaning: no bank expense leaks into them.
    assert {c["id"]: c["amount_centavos"] for c in months["2026-12"]["categories"]} == {
        "groceries": 8000, "transport": 6000, "shopping": 6000, "services": 20000,
        "tax": 700, "fees": 500}
    assert months["2026-11"]["categories"] == [] and months["2026-11"]["statement_count"] == 0


def test_history_equals_the_combined_month(client):
    months = _history(client)
    for month, point in months.items():
        overview = client.get(f"/api/overview/{month}")
        if point["combined_status"] == "missing":
            assert overview.status_code == 404
            continue
        body = overview.json()
        assert point["combined_spending_centavos"] == body["spending_centavos"]
        assert point["income_centavos"] == body["income_centavos"]
        assert point["net_centavos"] == body["net_centavos"]
        assert point["spending_centavos"] == body["card_spending_centavos"]
        assert point["bank_expense_centavos"] == body["bank_expense_centavos"]
        assert point["bank_income_centavos"] == body["bank_income_centavos"]
        assert point["combined_categories"] == body["categories"]


def test_history_bank_only_month_from_overlapping_statement(client, engine):
    # The overlap file (2026-12-01..2027-01-10) repeats December and adds -60.00 on 01-05.
    with Session(engine) as db, db.begin():
        _source_document(db, "doc-overlap", "c")
        db.flush()
        db.add(BankStatement(
            id="bs-overlap", bank_account_id="ba-synthetic", source_document_id="doc-overlap",
            raw_period_start="20261201000000[-03:EST]", raw_period_end="20270110000000[-03:EST]",
            period_start=date(2026, 12, 1), period_end=date(2027, 1, 10),
            status="accepted", new_row_count=1,
        ))
        db.flush()
        add_bank_row(db, 11, date(2027, 1, 5), -6000, "SINTETICO PADARIA EXEMPLO",
                     statement_id="bs-overlap")
    months = _history(client, "2026-12", "2027-01")
    assert _point_totals(months["2027-01"]) == (
        "missing", None, "available", 6000, 0, "partial", 6000, 0, -6000)
    assert _combined_categories(months["2027-01"]) == {"unassigned": 6000}
    # December is unchanged: duplicates of the overlap file are not rows.
    assert months["2026-12"]["combined_spending_centavos"] == 50190


def test_history_follows_merchant_treatment_rules(client):
    # The 432.00 rent boleto becomes a transfer: November expense 732.00 - 432.00 = 300.00.
    assert _classify(client, merchant_key="sintetico pag boleto aluguel",
                     treatment="transfer").status_code == 200
    nov = _history(client, "2026-11", "2026-11")["2026-11"]
    assert _point_totals(nov) == (
        "missing", None, "available", 30000, 500000, "partial", 30000, 500000, 470000)
    assert _combined_categories(nov) == {"unassigned": 30000}


# --- History window and category series ---
# Hand-calculated from ledger.json and the OFX rows above. Card categories (due month):
# Oct groceries 80.00 (Mercado), transport 20.00; Dec groceries 100.00 - 20.00 refund = 80.00,
# transport 60.00, shopping 30.00 + 30.00, services 200.00, tax 7.00, fees 5.00. Every bank
# row is "unassigned" until reclassified: Nov expenses 732.00, Dec 89.90 (with the bill).

CATEGORY_KEYS = ("category_card_centavos", "category_bank_centavos", "category_spending_centavos")


def _range(client) -> dict:
    resp = client.get("/api/months/range")
    assert resp.status_code == 200
    return resp.json()


def _category_series(client, category_id, start="2026-10", end="2027-01") -> dict:
    resp = client.get("/api/months", params={
        "from_month": start, "to_month": end, "category_id": category_id})
    assert resp.status_code == 200
    return {p["month"]: tuple(p[key] for key in CATEGORY_KEYS) for p in resp.json()["months"]}


def _login(engine) -> TestClient:
    client = TestClient(create_app(engine))
    resp = client.post("/api/auth/login", json={"password": PASSWORD})
    client.headers["X-CSRF-Token"] = resp.json()["csrf_token"]
    return client


def test_history_range_spans_card_bills_and_bank_statements(client):
    # Accepted bills: Oct and Dec (the Nov bill needs review); statement: Nov-Dec.
    assert _range(client) == {"first_month": "2026-10", "last_month": "2026-12",
                              "max_months": 120}


def test_history_range_extends_to_a_later_statement_period(client, engine):
    with Session(engine) as db, db.begin():
        _source_document(db, "doc-overlap", "c")
        db.flush()
        db.add(BankStatement(
            id="bs-overlap", bank_account_id="ba-synthetic", source_document_id="doc-overlap",
            raw_period_start="20261201000000[-03:EST]", raw_period_end="20270110000000[-03:EST]",
            period_start=date(2026, 12, 1), period_end=date(2027, 1, 10),
            status="accepted", new_row_count=0,
        ))
    assert _range(client)["last_month"] == "2027-01"


def test_history_range_ignores_statements_under_review(engine):
    seed_bank(engine)
    with Session(engine) as db, db.begin():
        for statement in db.scalars(select(Statement)):
            statement.status = "needs_review"
    client = _login(engine)
    assert _range(client) == {"first_month": "2026-11", "last_month": "2026-12",
                              "max_months": 120}
    with Session(engine) as db, db.begin():
        db.get(BankStatement, "bs-main").status = "needs_review"
    assert _range(client) == {"first_month": None, "last_month": None, "max_months": 120}


def test_history_range_keeps_missing_months_inside_the_window(engine):
    # Card bills only: Oct and Dec accepted; November's bill needs review.
    client = _login(engine)
    window = _range(client)
    assert (window["first_month"], window["last_month"]) == ("2026-10", "2026-12")
    months = _history(client, window["first_month"], window["last_month"])
    assert [(m, p["combined_status"], p["combined_spending_centavos"])
            for m, p in months.items()] == [
        ("2026-10", "partial", 10000), ("2026-11", "missing", None),
        ("2026-12", "partial", 41200)]


def test_history_range_requires_a_session(engine):
    assert TestClient(create_app(engine)).get("/api/months/range").status_code == 401


def test_history_category_series_combines_card_and_bank(client):
    # (card, bank, combined); null where that source has no bill or statement.
    assert _category_series(client, "groceries") == {
        "2026-10": (8000, None, 8000),
        "2026-11": (None, 0, 0),
        "2026-12": (8000, 0, 8000),
        "2027-01": (None, None, None),
    }
    assert _category_series(client, "unassigned") == {
        "2026-10": (0, None, 0),
        "2026-11": (None, 73200, 73200),
        "2026-12": (0, 8990, 8990),
        "2027-01": (None, None, None),
    }
    # The pharmacy PIX joins Mercado: December groceries = card 80.00 + bank 89.90.
    assert _classify(client, merchant_key="sintetico pix farmacia exemplo",
                     category_id="groceries").status_code == 200
    series = _category_series(client, "groceries", "2026-12", "2026-12")
    assert series == {"2026-12": (8000, 8990, 16990)}
    assert _category_series(client, "unassigned", "2026-12", "2026-12") == {
        "2026-12": (0, 0, 0)}


def test_history_category_series_add_up_to_the_month(client):
    categories = [c["id"] for c in client.get("/api/categories").json()["categories"]]
    totals = _history(client)
    for month, point in totals.items():
        parts = [_category_series(client, cid, month, month)[month] for cid in categories]
        if point["combined_status"] == "missing":
            assert all(part == (None, None, None) for part in parts)
            continue
        assert sum(part[2] for part in parts) == point["combined_spending_centavos"]


def test_history_category_echo_and_validation(client):
    body = client.get("/api/months", params={
        "from_month": "2026-12", "to_month": "2026-12", "category_id": "groceries"}).json()
    assert (body["category_id"], body["category"]) == ("groceries", "Mercado")
    plain = client.get("/api/months", params={"from_month": "2026-12", "to_month": "2026-12"})
    point = plain.json()["months"][0]
    assert plain.json()["category_id"] is None
    assert all(point[key] is None for key in CATEGORY_KEYS)
    unknown = client.get("/api/months", params={
        "from_month": "2026-12", "to_month": "2026-12", "category_id": "no-such-category"})
    assert unknown.status_code == 422
