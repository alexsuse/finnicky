"""ING-04: Itaú OFX checking-account import and card-bill payment matching.

Synthetic data only. Expected values come from expected-bank.json, which was calculated
by hand from the fixture rows, not from application code.
"""

import json
from datetime import UTC, date, datetime
from pathlib import Path
from uuid import uuid4

import pytest
from alembic import command
from alembic.config import Config
from fastapi.testclient import TestClient
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.auth.cli import set_owner_password
from app.finance.merchants import merchant_key
from app.imports import service
from app.imports.ofx.parser import parse_ofx_amount, parse_ofx_bytes
from app.imports.ofx.service import OFX_ADAPTER_VERSION
from app.main import create_app
from app.storage.database import make_engine
from app.storage.models import (
    BankAccount,
    BankStatement,
    BankTransaction,
    Category,
    ImportRunFile,
    MerchantCategory,
    MerchantTreatment,
    SourceDocument,
    Statement,
)

FIXTURES = Path(__file__).parent / "fixtures" / "synthetic"
MAIN = (FIXTURES / "synthetic-bank-statement.ofx").read_bytes()
OVERLAP = (FIXTURES / "synthetic-bank-statement-overlap.ofx").read_bytes()
PDF = (FIXTURES / "layout-exercise.pdf").read_bytes()
EXPECTED = json.loads((FIXTURES / "expected-bank.json").read_text(encoding="utf-8"))
PASSWORD = "synthetic-ing04-test-password"

HEADER = (
    "OFXHEADER:100\nDATA:OFXSGML\nVERSION:102\nSECURITY:NONE\nENCODING:USASCII\n"
    "CHARSET:1252\nCOMPRESSION:NONE\nOLDFILEUID:NONE\nNEWFILEUID:NONE\n\n"
)


def synthetic_ofx(rows, *, currency="BRL", acct="0000999990", start="20261101",
                  end="20261231"):
    """Build a synthetic Itaú-style OFX 1.02 file. rows: (fitid, yyyymmdd, amount, memo)."""
    body = "".join(
        f"<STMTTRN>\n<TRNTYPE>{'DEBIT' if amount.startswith('-') else 'CREDIT'}\n"
        f"<DTPOSTED>{day}120000[-03:EST]\n<TRNAMT>{amount}\n<FITID>{fitid}\n"
        f"<MEMO>{memo}\n</STMTTRN>\n"
        for fitid, day, amount, memo in rows
    )
    return (
        HEADER
        + "<OFX>\n<BANKMSGSRSV1>\n<STMTTRNRS>\n<TRNUID>1\n<STMTRS>\n"
        + f"<CURDEF>{currency}\n<BANKACCTFROM>\n<BANKID>0341\n<ACCTID>{acct}\n"
        + "<ACCTTYPE>CHECKING\n</BANKACCTFROM>\n<BANKTRANLIST>\n"
        + f"<DTSTART>{start}000000[-03:EST]\n<DTEND>{end}000000[-03:EST]\n"
        + body
        + "</BANKTRANLIST>\n<LEDGERBAL>\n<BALAMT>0.00\n"
        + f"<DTASOF>{end}000000[-03:EST]\n</LEDGERBAL>\n</STMTRS>\n</STMTTRNRS>\n"
        + "</BANKMSGSRSV1>\n</OFX>\n"
    ).encode("cp1252")


@pytest.fixture
def engine(tmp_path):
    engine = make_engine(tmp_path / "ing04.sqlite3")
    config = Config("alembic.ini")
    config.attributes["engine"] = engine
    command.upgrade(config, "head")
    yield engine
    engine.dispose()


@pytest.fixture
def do_import(engine, tmp_path):
    def run(data: bytes, filename: str = "synthetic.ofx") -> ImportRunFile:
        run_id = service.start_import_run(engine)
        service.import_document_bytes(
            engine, run_id=run_id, filename=filename, data=data,
            archive_dir=tmp_path / "archive",
        )
        service.finish_import_run(engine, run_id)
        with Session(engine) as db:
            return db.scalars(
                select(ImportRunFile).where(ImportRunFile.run_id == run_id)
            ).one()

    return run


def rows(engine) -> dict[str, BankTransaction]:
    with Session(engine) as db:
        return {r.fitid: r for r in db.scalars(select(BankTransaction))}


def month_totals(engine, month: str) -> dict[str, int]:
    """Independent month totals per data-model.md: only accepted statements count."""
    totals = {"income_centavos": 0, "expense_centavos": 0, "transfer_centavos": 0,
              "card_payment_centavos": 0}
    with Session(engine) as db:
        for row in db.scalars(
            select(BankTransaction)
            .join(BankStatement, BankStatement.id == BankTransaction.bank_statement_id)
            .where(BankTransaction.month == month, BankStatement.status == "accepted")
        ):
            amount = row.amount_centavos
            if row.treatment == "income":
                totals["income_centavos"] += amount
            elif row.treatment == "transfer":
                totals["transfer_centavos"] += abs(amount)
            else:
                totals[f"{row.treatment}_centavos"] += -amount
    totals["net_centavos"] = totals["income_centavos"] - totals["expense_centavos"]
    return totals


def test_parser_reads_sgml_fields_as_integer_centavos() -> None:
    parsed = parse_ofx_bytes(MAIN)
    account = EXPECTED["account"]
    main = EXPECTED["main_file"]
    assert parsed.warnings == []
    assert (parsed.bank_id, parsed.account_id) == (account["bank_id"], account["account_number"])
    assert parsed.currency == "BRL" and parsed.account_type == "CHECKING"
    assert [parsed.period_start.isoformat(), parsed.period_end.isoformat()] == main["period"]
    assert parsed.raw_period_start == "20261101000000[-03:EST]"
    assert parsed.ledger_balance_centavos == main["ledger_balance_centavos"]
    assert parsed.balance_as_of.isoformat() == main["balance_as_of"]
    assert len(parsed.transactions) == main["rows"]
    first = parsed.transactions[0]
    assert (first.fitid, first.amount_centavos, first.posted_date) == (
        "90000000001", 500000, date(2026, 11, 2))
    assert first.raw_posted == "20261102120000[-03:EST]"
    assert first.memo == "SINTETICO SALARIO EMPRESA EXEMPLO"


def test_parser_amounts_and_xml_form() -> None:
    assert parse_ofx_amount("-89.90") == (-8990, False)
    assert parse_ofx_amount("25,5") == (2550, False)
    assert parse_ofx_amount("+1.500") == (150, False)
    assert parse_ofx_amount("1.005") == (100, True)
    assert parse_ofx_amount("abc") == (None, False)
    xml = (
        b'<?xml version="1.0" encoding="UTF-8"?>\n<?OFX OFXHEADER="200" VERSION="220"?>\n'
        b"<OFX><BANKMSGSRSV1><STMTTRNRS><STMTRS><CURDEF>BRL</CURDEF><BANKACCTFROM>"
        b"<BANKID>0341</BANKID><ACCTID>0000999990</ACCTID><ACCTTYPE>CHECKING</ACCTTYPE>"
        b"</BANKACCTFROM><BANKTRANLIST><DTSTART>20261101</DTSTART><DTEND>20261130</DTEND>"
        b"<STMTTRN><TRNTYPE>DEBIT</TRNTYPE><DTPOSTED>20261103</DTPOSTED>"
        b"<TRNAMT>-10.00</TRNAMT><FITID>X1</FITID><NAME>SINTETICO P\xc3\x83O</NAME>"
        b"</STMTTRN></BANKTRANLIST></STMTRS></STMTTRNRS></BANKMSGSRSV1></OFX>"
    )
    parsed = parse_ofx_bytes(xml)
    assert parsed.warnings == []
    assert parsed.transactions[0].memo == "SINTETICO PÃO"
    assert parsed.transactions[0].amount_centavos == -1000


def test_cp1252_memo_is_decoded() -> None:
    data = synthetic_ofx([("A1", "20261103", "-1.00", "SINTETICO PADARIA SÃO JOÃO")])
    assert parse_ofx_bytes(data).transactions[0].memo == "SINTETICO PADARIA SÃO JOÃO"


def test_main_file_import(engine, do_import, tmp_path) -> None:
    run_file = do_import(MAIN)
    assert run_file.status == "accepted"
    assert run_file.statement_id is None
    with Session(engine) as db:
        account = db.scalars(select(BankAccount)).one()
        assert account.last4 == EXPECTED["account"]["last4"]
        assert account.account_number == EXPECTED["account"]["account_number"]
        assert account.label == "Conta Itaú ••9990"
        statement = db.scalars(select(BankStatement)).one()
        main = EXPECTED["main_file"]
        assert statement.status == "accepted"
        assert [statement.period_start.isoformat(), statement.period_end.isoformat()] == (
            main["period"])
        assert statement.ledger_balance_centavos == main["ledger_balance_centavos"]
        assert statement.balance_as_of.isoformat() == main["balance_as_of"]
        assert (statement.new_row_count, statement.duplicate_row_count) == (main["rows"], 0)
        doc = db.get(SourceDocument, run_file.source_document_id)
        assert doc.adapter_version == OFX_ADAPTER_VERSION
        assert doc.archive_key.endswith(".ofx") and doc.status == "accepted"
        assert (tmp_path / "archive" / doc.archive_key).read_bytes() == MAIN
    stored = rows(engine)
    assert len(stored) == EXPECTED["main_file"]["rows"]
    assert {r.month for r in stored.values()} == {"2026-11", "2026-12"}
    pix = [r for r in stored.values() if r.memo == "SINTETICO PIX MERCADO EXEMPLO"]
    assert sorted(r.fitid for r in pix) == ["90000000002", "90000000003"]
    assert all(r.amount_centavos == -15000 for r in pix)
    assert stored["90000000001"].treatment == "income"
    assert stored["90000000007"].treatment == "expense"
    assert stored["90000000007"].merchant_key == merchant_key("SINTETICO DEB AUTOMATICO")
    assert all(r.category_id == "unassigned" for r in stored.values())
    months = EXPECTED["months_default_treatment"]
    assert month_totals(engine, "2026-11") == months["2026-11"]
    assert month_totals(engine, "2026-12") == months["2026-12_without_card_bill"]


def test_overlap_file_and_file_duplicate(engine, do_import) -> None:
    do_import(MAIN)
    run_file = do_import(OVERLAP, "overlap.ofx")
    overlap = EXPECTED["overlap_file"]
    assert run_file.status == "accepted"
    with Session(engine) as db:
        statement = db.scalars(
            select(BankStatement).where(
                BankStatement.source_document_id == run_file.source_document_id)
        ).one()
        assert (statement.new_row_count, statement.duplicate_row_count) == (
            overlap["new_rows"], overlap["duplicates"])
        assert statement.ledger_balance_centavos == overlap["ledger_balance_centavos"]
        assert db.scalars(select(BankAccount)).all().__len__() == 1
    stored = rows(engine)
    assert len(stored) == EXPECTED["main_file"]["rows"] + overlap["new_rows"]
    assert stored["90000000011"].month == overlap["new_row_month"]

    again = do_import(OVERLAP, "overlap-again.ofx")
    assert again.status == "duplicate"
    assert again.source_document_id == run_file.source_document_id
    assert len(rows(engine)) == EXPECTED["main_file"]["rows"] + overlap["new_rows"]


@pytest.mark.parametrize("bill_first", [True, False])
def test_card_payment_linked_in_either_order(engine, do_import, bill_first) -> None:
    files = [PDF, MAIN] if bill_first else [MAIN, PDF]
    for data in files:
        assert do_import(data, "x.pdf" if data is PDF else "x.ofx").status == "accepted"
    card = EXPECTED["card_payment"]
    with Session(engine) as db:
        bill = db.scalars(select(Statement)).one()
        assert bill.due_date.isoformat() == card["card_bill_due_date"]
        assert bill.amount_due_centavos == -card["amount_centavos"]
    stored = rows(engine)
    paid = stored[card["fitid"]]
    assert (paid.treatment, paid.card_statement_id) == ("card_payment", bill.id)
    assert paid.amount_centavos == card["amount_centavos"]
    rent = stored[card["not_linked_fitid"]]
    assert (rent.treatment, rent.card_statement_id, rent.review_reason) == (
        "expense", None, None)
    months = EXPECTED["months_default_treatment"]
    assert month_totals(engine, "2026-11") == months["2026-11"]
    assert month_totals(engine, "2026-12") == months["2026-12_with_card_bill"]

    # Idempotent: an overlapping file re-runs matching without changing the link.
    do_import(OVERLAP, "overlap.ofx")
    paid = rows(engine)[card["fitid"]]
    assert (paid.treatment, paid.card_statement_id) == ("card_payment", bill.id)


def test_ambiguous_card_payment_is_flagged_not_linked(engine, do_import) -> None:
    do_import(PDF, "bill.pdf")
    data = synthetic_ofx([
        ("A1", "20261203", "-432.00", "SINTETICO DEB AUTOMATICO"),
        ("A2", "20261208", "-432.00", "SINTETICO PIX OUTRO"),
        ("A3", "20261115", "-432.00", "SINTETICO FORA DA JANELA"),
    ])
    assert do_import(data).status == "accepted"
    stored = rows(engine)
    for fitid in ("A1", "A2"):
        assert stored[fitid].treatment == "expense"
        assert stored[fitid].card_statement_id is None
        assert stored[fitid].review_reason == "ambiguous_card_payment"
    assert stored["A3"].review_reason is None


def test_debit_matching_two_bills_is_flagged(engine, do_import) -> None:
    do_import(PDF, "bill.pdf")
    with Session(engine) as db, db.begin():
        bill = db.scalars(select(Statement)).one()
        db.add(Statement(
            id=str(uuid4()), account_id=bill.account_id, source_key="synthetic-second",
            due_date=date(2026, 12, 8), month="2026-12",
            amount_due_centavos=bill.amount_due_centavos, previous_balance_centavos=0,
            payments_centavos=0, adjustments_centavos=0, status="accepted",
        ))
    do_import(MAIN)
    paid = rows(engine)[EXPECTED["card_payment"]["fitid"]]
    assert paid.card_statement_id is None and paid.treatment == "expense"
    assert paid.review_reason == "ambiguous_card_payment"


def test_card_payment_beats_owner_treatment_rule(engine, do_import) -> None:
    with Session(engine) as db, db.begin():
        db.add(MerchantTreatment(
            merchant_key=merchant_key("SINTETICO DEB AUTOMATICO"), treatment="transfer",
            updated_at=datetime.now(UTC),
        ))
    do_import(MAIN)
    assert rows(engine)["90000000007"].treatment == "transfer"
    do_import(PDF, "bill.pdf")
    assert rows(engine)["90000000007"].treatment == "card_payment"


def test_owner_rules_apply_to_new_rows(engine, do_import) -> None:
    key = merchant_key("SINTETICO APLICACAO CDB")
    with Session(engine) as db, db.begin():
        db.add(Category(id="investments", name="Investimentos (sintético)"))
        db.flush()
        now = datetime.now(UTC)
        db.add(MerchantTreatment(merchant_key=key, treatment="transfer", updated_at=now))
        db.add(MerchantCategory(merchant_key=key, category_id="investments", updated_at=now))
    do_import(MAIN)
    row = rows(engine)["90000000004"]
    assert (row.treatment, row.category_id) == ("transfer", "investments")
    assert rows(engine)["90000000008"].category_id == "unassigned"


def _assert_review_without_rows(engine, run_file, code) -> None:
    assert run_file.status == "needs_review"
    codes = [w["code"] for w in json.loads(run_file.warnings_json)]
    assert code in codes
    with Session(engine) as db:
        doc = db.get(SourceDocument, run_file.source_document_id)
        assert doc.status == "needs_review"
        statement = db.scalars(
            select(BankStatement).where(BankStatement.source_document_id == doc.id)
        ).one()
        assert statement.status == "needs_review"
        assert db.scalars(
            select(BankTransaction).where(BankTransaction.bank_statement_id == statement.id)
        ).all() == []


def test_fitid_conflict_goes_to_review(engine, do_import) -> None:
    do_import(MAIN)
    changed = synthetic_ofx([
        ("90000000008", "20261210", "-98.90", "SINTETICO PIX FARMACIA EXEMPLO"),
        ("90000000099", "20261211", "-1.00", "SINTETICO NOVA"),
    ])
    run_file = do_import(changed)
    _assert_review_without_rows(engine, run_file, "fitid_conflict")
    assert "9890" not in run_file.warnings_json and "98.90" not in run_file.warnings_json
    assert "90000000099" not in rows(engine)


def test_non_brl_file_goes_to_review(engine, do_import) -> None:
    run_file = do_import(synthetic_ofx(
        [("U1", "20261203", "-10.00", "SINTETICO USD")], currency="USD"))
    _assert_review_without_rows(engine, run_file, "unsupported_currency")
    assert rows(engine) == {}


def test_duplicate_fitid_within_file_goes_to_review(engine, do_import) -> None:
    run_file = do_import(synthetic_ofx([
        ("D1", "20261203", "-10.00", "SINTETICO A"),
        ("D1", "20261204", "-10.00", "SINTETICO A"),
    ]))
    _assert_review_without_rows(engine, run_file, "duplicate_fitid")


def test_unreadable_ofx_fails_without_raising(engine, do_import) -> None:
    run_file = do_import(HEADER.encode() + b"<OFX><SIGNONMSGSRSV1></SIGNONMSGSRSV1></OFX>")
    assert run_file.status == "failed"
    again = do_import(HEADER.encode() + b"<OFX><SIGNONMSGSRSV1></SIGNONMSGSRSV1></OFX>")
    assert again.status == "failed"
    assert again.source_document_id == run_file.source_document_id
    assert rows(engine) == {}


def test_accounts_are_bound_by_full_account_id(engine, do_import) -> None:
    do_import(MAIN)
    # Same last four digits, different full account ID: a different account.
    do_import(synthetic_ofx(
        [("90000000001", "20261203", "-10.00", "SINTETICO OUTRA CONTA")], acct="0000119990"))
    with Session(engine) as db:
        accounts = db.scalars(select(BankAccount)).all()
        assert len(accounts) == 2
        assert {a.last4 for a in accounts} == {"9990"}
    assert len(rows(engine)) == EXPECTED["main_file"]["rows"]  # keyed by fitid in helper
    with Session(engine) as db:
        assert len(db.scalars(select(BankTransaction)).all()) == EXPECTED["main_file"]["rows"] + 1


def test_upload_api_reports_bank_statement_months(engine, tmp_path) -> None:
    with Session(engine) as db:
        set_owner_password(db, PASSWORD)
    app = create_app(engine, import_config=(None, tmp_path / "archive", "synthetic"))
    with TestClient(app) as client:
        csrf = client.post("/api/auth/login", json={"password": PASSWORD}).json()["csrf_token"]
        response = client.post(
            "/api/import-uploads",
            content=MAIN,
            headers={"X-CSRF-Token": csrf, "Content-Type": "application/x-ofx",
                     "X-Upload-Filename": "extrato-sintetico.ofx"},
        )
        assert response.status_code == 200
        file = response.json()["files"][0]
        assert file["status"] == "accepted"
        assert file["document_kind"] == "bank_statement"
        assert file["report_months"] == ["2026-11", "2026-12"]
