"""Tests for periods of months (D23): app.finance.period, GET /api/overview and /api/bank.

SYNTHETIC data only: the demo card ledger (Oct and Dec bills, a needs_review Nov bill) and
the synthetic OFX rows of test_bank_reports. Expected values are worked out by hand from
fixtures/synthetic/README.md and ledger.json; the comments show the arithmetic.
"""

from datetime import date

import pytest
from sqlalchemy import update
from sqlalchemy.orm import Session

from app.finance.bank import combined_month, history_point
from app.finance.period import PeriodError, combined_period, month_range
from app.storage.models import BankStatement, BankTransaction
from tests.test_bank_reports import (  # noqa: F401
    _source_document,
    add_bank_row,
    client,
    engine,
    seed_bank,
)


@pytest.fixture
def db(engine):  # noqa: F811 (pytest fixture from test_bank_reports)
    seed_bank(engine)
    with Session(engine) as session:
        yield session


def _categories(period) -> dict:
    return {item.id: item.amount_centavos for item in period.categories}


def test_october_to_december_by_hand(db):
    period = combined_period(db, "2026-10", "2026-12")
    # Card bills by due month: Oct 80.00 + 20.00 = 100.00; Nov only under review (missing);
    # Dec 100 + 60 + 30 + 30 - 20 + 200 + 7 + 5 = 412.00.
    assert [(m.month, m.card_spending) for m in period.months] == [
        ("2026-10", 10000), ("2026-11", None), ("2026-12", 41200)]
    # Bank by posting month: no statement covers Oct; Nov expense 150 + 150 + 432 = 732.00,
    # income 5000.00; Dec expense 89.90, income 20.00 (the 432.00 debit pays the Dec bill).
    assert [(m.month, m.bank_expense, m.bank_income, m.bank_coverage) for m in period.months] == [
        ("2026-10", None, None, "missing"), ("2026-11", 73200, 500000, "full"),
        ("2026-12", 8990, 2000, "full")]
    assert [m.status for m in period.months] == ["partial", "partial", "complete"]
    assert period.status == "partial"
    assert period.missing_card_months == ["2026-11"]
    assert period.missing_bank_months == ["2026-10"]

    assert period.card_spending == 51200  # 100.00 + 412.00
    assert period.bank_expense == 82190  # 732.00 + 89.90
    assert period.bank_income == 502000  # 5000.00 + 20.00
    assert period.spending == 133390  # 512.00 + 821.90
    assert period.net == 368610  # 5020.00 - 1333.90
    assert period.bank_transfer == 132550  # 1000.00 + 25.50 + 300.00
    assert period.card_payment == 43200
    assert _categories(period) == {
        "groceries": 16000,  # Oct 80 + Dec (100 - 20)
        "transport": 8000,  # Oct 20 + Dec 60
        "shopping": 6000, "services": 20000, "tax": 700, "fees": 500,
        "unassigned": 82190,  # bank expenses have no category yet
    }
    assert sum(_categories(period).values()) == period.spending


def test_amount_due_is_listed_per_bill_not_summed(db):
    period = combined_period(db, "2026-10", "2026-12")
    assert [(b.month, b.amount_due, b.paid_on, b.paid, b.payment_in_period)
            for b in period.bills] == [
        ("2026-10", 10000, None, None, False),  # No statement covers its due date.
        ("2026-12", 43200, date(2026, 12, 4), 43200, True)]
    # Dec carries 100.00 - 80.00 = 20.00 from Oct, so a sum of amounts due (532.00) counts
    # those 20.00 twice and differs from the spending of the two bills (512.00).
    assert sum(b.amount_due for b in period.bills) - period.card_spending == 2000
    assert [(p.card_month, p.paid, p.bill_in_period) for p in period.payments] == [
        ("2026-12", 43200, True)]


def test_unreviewed_merchants_are_a_union(db):
    # Card: mercado, transporte (Oct and Dec), loja, estorno mercado, servico internacional,
    # iof internacional, tarifa = 7. Bank Nov: salario, pix mercado, aplicacao cdb, boleto
    # aluguel, rend = 5. Bank Dec without the bill payment: pix farmacia, estorno farmacia,
    # resgate cdb = 3. Union 15; the sum of monthly counts is 2 + 5 + 10 = 17.
    assert combined_period(db, "2026-10", "2026-12").unreviewed_merchants == 15
    months = ("2026-10", "2026-11", "2026-12")
    monthly = [combined_month(db, m).unreviewed_merchants for m in months]
    assert monthly == [2, 5, 10]


def test_single_month_and_sum_of_months_match_existing_reports(db):
    months = month_range("2026-09", "2027-01")
    for month in months:
        period = combined_period(db, month, month)
        overview = combined_month(db, month)
        if overview is None:
            assert period.status == "missing"
            continue
        assert (period.spending, period.income, period.net) == (
            overview.spending_centavos, overview.income_centavos, overview.net_centavos)
        assert period.categories == overview.categories
        assert period.unreviewed_merchants == overview.unreviewed_merchants
        assert [(p.card_statement_id, p.paid, p.paid_on) for p in period.payments] == [
            (p.card_statement_id, p.paid_centavos, p.paid_on) for p in overview.card_payments]

    period = combined_period(db, months[0], months[-1])
    points = [history_point(db, month) for month in months]
    assert period.spending == sum(p.combined_spending_centavos or 0 for p in points)
    assert period.income == sum(p.income_centavos or 0 for p in points)
    assert [m.status for m in period.months] == [p.combined_status for p in points]


def test_payment_posted_before_the_due_month(db):
    # Move the 432.00 payment of the bill due 2026-12-05 to 2026-11-30 (inside D15's window).
    db.execute(update(BankTransaction).where(BankTransaction.id == "bt-7")
               .values(posted_date=date(2026, 11, 30), month="2026-11"))
    db.commit()

    nov = combined_period(db, "2026-11", "2026-11")
    assert nov.spending == 73200 and nov.card_payment == 43200  # Excluded, not spending.
    assert [(p.card_month, p.bill_in_period) for p in nov.payments] == [("2026-12", False)]
    assert nov.bills == []

    dec = combined_period(db, "2026-12", "2026-12")
    assert dec.payments == []
    assert [(b.paid_on, b.payment_in_period) for b in dec.bills] == [(date(2026, 11, 30), False)]
    assert dec.spending == 41200 + 8990

    both = combined_period(db, "2026-11", "2026-12")
    assert both.spending == 73200 + 41200 + 8990  # Each counted once; the payment never.
    assert [(b.payment_in_period, p.bill_in_period) for b, p in zip(both.bills, both.payments)] == [
        (True, True)]


def test_statement_covering_part_of_a_month(db, engine):  # noqa: F811
    # The overlap file covers 2026-12-01..2027-01-10 and adds -60.00 on 2027-01-05.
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
    db.commit()

    period = combined_period(db, "2026-11", "2027-02", include_transactions=True)
    assert [(m.month, m.bank_coverage) for m in period.months] == [
        ("2026-11", "full"), ("2026-12", "full"), ("2027-01", "partial"),
        ("2027-02", "missing")]
    assert period.partial_bank_months == ["2027-01"]
    assert period.bank_expense == 73200 + 8990 + 6000

    # Timeline: each month's timeline in month order. Nov: 6 bank rows. Dec: the 8 card rows
    # of the Dec bill (purchases dated in Nov) and the 4 bank rows posted in Dec, with the
    # two undated 01/10 installments ending the December block. Jan: 1 bank row.
    rows = period.transactions
    assert len(rows) == 6 + 12 + 1
    assert [r.raw_date for r in rows[-3:-1]] == ["01/10", "01/10"]
    assert all(r.occurred_on is None for r in rows[-3:-1])
    assert rows[-1].occurred_on == date(2027, 1, 5)
    assert sum(-r.amount_centavos for r in rows if r.effect == "spending") == period.spending


def test_period_bounds():
    assert len(month_range("2017-01", "2026-12")) == 120
    assert month_range("2026-11", "2027-02") == ["2026-11", "2026-12", "2027-01", "2027-02"]
    for start, end in [("2026-12", "2026-11"), ("2016-12", "2026-12"), ("2026-13", "2026-12"),
                       ("26-01", "2026-02")]:
        with pytest.raises(PeriodError):
            month_range(start, end)


# --- API -----------------------------------------------------------------------------------


def test_overview_period_api_by_hand(client):  # noqa: F811
    body = client.get("/api/overview", params={"from_month": "2026-10",
                                               "to_month": "2026-12"}).json()
    assert (body["from_month"], body["to_month"], body["status"]) == (
        "2026-10", "2026-12", "partial")
    assert [m["status"] for m in body["months"]] == ["partial", "partial", "complete"]
    assert body["missing_card_months"] == ["2026-11"]
    assert body["missing_bank_months"] == ["2026-10"]
    assert body["partial_bank_months"] == []
    assert (body["card_spending_centavos"], body["bank_expense_centavos"],
            body["spending_centavos"], body["income_centavos"], body["net_centavos"]) == (
        51200, 82190, 133390, 502000, 368610)
    assert [(b["card_month"], b["amount_due_centavos"], b["payment_in_period"])
            for b in body["bills"]] == [("2026-10", 10000, False), ("2026-12", 43200, True)]
    assert [(p["card_month"], p["paid_centavos"]) for p in body["payments"]] == [
        ("2026-12", 43200)]
    assert body["unreviewed_merchants"] == 15
    assert body["transactions_omitted"] is False
    assert len(body["transactions"]) == 2 + 6 + 12  # Oct card rows, Nov bank, Dec both.


def test_one_month_period_equals_month_overview(client):  # noqa: F811
    for month in ("2026-10", "2026-11", "2026-12"):
        month_body = client.get(f"/api/overview/{month}").json()
        period = client.get("/api/overview", params={"from_month": month,
                                                     "to_month": month}).json()
        for key in ("spending_centavos", "income_centavos", "net_centavos",
                    "categories", "unreviewed_merchants", "transactions"):
            assert period[key] == month_body[key], (month, key)


def test_long_period_omits_timeline(client):  # noqa: F811
    body = client.get("/api/overview", params={"from_month": "2026-01",
                                               "to_month": "2026-12"}).json()
    assert body["transactions_omitted"] is False
    body = client.get("/api/overview", params={"from_month": "2025-12",
                                               "to_month": "2026-12"}).json()
    assert body["transactions"] is None and body["transactions_omitted"] is True
    assert body["spending_centavos"] == 133390


def test_bank_period_api(client):  # noqa: F811
    body = client.get("/api/bank", params={"from_month": "2026-10",
                                           "to_month": "2026-12"}).json()
    assert [(m["month"], m["coverage"], m["expense_centavos"]) for m in body["months"]] == [
        ("2026-10", "missing", None), ("2026-11", "full", 73200), ("2026-12", "full", 8990)]
    assert body["missing_months"] == ["2026-10"] and body["partial_months"] == []
    assert (body["income_centavos"], body["expense_centavos"], body["net_centavos"]) == (
        502000, 82190, 502000 - 82190)
    assert body["card_payment_centavos"] == 43200
    nov = client.get("/api/bank/months/2026-11").json()
    dec = client.get("/api/bank/months/2026-12").json()
    assert body["transactions"] == nov["transactions"] + dec["transactions"]
    assert [s["id"] for s in body["statements"]] == sorted(
        {s["id"] for s in nov["statements"] + dec["statements"]})

    income = client.get("/api/bank", params={"from_month": "2026-11", "to_month": "2026-12",
                                             "treatment": "income"}).json()
    assert income["filters_applied"] is True
    assert income["income_centavos"] == 502000  # Filters narrow rows, not totals.
    assert {t["treatment"] for t in income["transactions"]} == {"income"}


def test_period_errors(client):  # noqa: F811
    def get(path, start, end):
        return client.get(path, params={"from_month": start, "to_month": end}).status_code

    for path in ("/api/overview", "/api/bank"):
        assert get(path, "2026-12", "2026-11") == 400  # Reversed.
        assert get(path, "2016-12", "2026-12") == 400  # 121 months.
        assert get(path, "2026-13", "2026-12") == 422
        assert get(path, "2027-01", "2027-03") == 404  # Nothing covers it.
        assert client.get(path).status_code == 422
    assert get("/api/bank", "2026-09", "2026-10") == 404  # Card bill only, no bank data.
    assert get("/api/overview", "2026-09", "2026-10") == 200


def test_period_routes_require_a_session(engine):  # noqa: F811
    from fastapi.testclient import TestClient

    from app.main import create_app

    anonymous = TestClient(create_app(engine))
    params = {"from_month": "2026-11", "to_month": "2026-12"}
    assert anonymous.get("/api/overview", params=params).status_code == 401
    assert anonymous.get("/api/bank", params=params).status_code == 401
