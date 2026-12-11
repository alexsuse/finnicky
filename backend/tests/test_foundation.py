import json
from pathlib import Path

import pytest
from alembic import command
from alembic.config import Config
from fastapi.testclient import TestClient
from sqlalchemy import inspect, text
from sqlalchemy.orm import Session

from app.auth.cli import set_owner_password
from app.imports.contracts import DraftTransaction
from app.main import create_app
from app.seed_demo import seed
from app.storage.database import make_engine

EXPECTED = json.loads((Path(__file__).parent / "fixtures/synthetic/expected.json").read_text())


@pytest.fixture
def database(tmp_path):
    engine = make_engine(tmp_path / "test.sqlite3")
    config = Config(str(Path(__file__).parents[1] / "alembic.ini"))
    config.attributes["engine"] = engine
    command.upgrade(config, "head")
    seed(engine)
    with Session(engine) as db:
        set_owner_password(db, "synthetic-test-passphrase")
    yield engine
    engine.dispose()


@pytest.fixture
def client(database):
    c = TestClient(create_app(database))
    resp = c.post("/api/auth/login", json={"password": "synthetic-test-passphrase"})
    assert resp.status_code == 200
    return c


def test_history_detail_and_independent_totals(client):
    history = client.get("/api/months").json()["months"]
    assert {p["month"]: p["spending_centavos"] for p in history} == EXPECTED["history"]
    assert history[1]["status"] == "missing"
    december = client.get("/api/months/2026-12").json()
    expected = EXPECTED["december"]
    assert december["spending_centavos"] == expected["spending_centavos"]
    assert december["statement_amount_due_centavos"] == expected["statement_amount_due_centavos"]
    assert len(december["transactions"]) == expected["transaction_count"]
    assert {r["id"]: r["amount_centavos"] for r in december["categories"]} == expected["categories"]
    assert {
        r["id"] or "unassigned": r["amount_centavos"] for r in december["cardholders"]
    } == expected["cardholders"]
    assert client.get("/api/months/2026-11").status_code == 404
    assert (
        client.get("/api/months/2026-10").json()["spending_centavos"]
        == history[0]["spending_centavos"]
    )


def test_filters_keep_statement_amount_separate(client):
    for holder, amount in EXPECTED["december"]["cardholders"].items():
        result = client.get("/api/months/2026-12", params={"cardholder_id": holder}).json()
        assert result["spending_centavos"] == amount
        assert result["statement_amount_due_centavos"] == 43200
        assert result["filters_applied"]
    result = client.get("/api/months/2026-12?category_id=groceries").json()
    assert result["spending_centavos"] == 8000
    assert any(row["amount_centavos"] < 0 for row in result["transactions"])
    empty = client.get("/api/months/2026-12?category_id=missing").json()
    assert empty["spending_centavos"] == 0 and empty["transactions"] == []


def test_reseed_refuses_overwrite_and_fk_enforced(database):
    with pytest.raises(ValueError, match="not empty"):
        seed(database)
    with database.connect() as connection:
        assert connection.scalar(text("PRAGMA foreign_keys")) == 1
        assert connection.scalar(text("SELECT count(*) FROM transactions")) == 10
    assert "statements" in inspect(database).get_table_names()


@pytest.mark.parametrize(
    "url,status",
    [
        ("/api/months?from_month=2026-13", 422),
        ("/api/months?from_month=2027-01&to_month=2026-01", 400),
        ("/api/months?from_month=2000-01&to_month=2026-01", 400),
        ("/api/months/nope", 422),
        ("/api/not-a-route", 404),
    ],
)
def test_error_contract(client, url, status):
    response = client.get(url)
    assert response.status_code == status
    assert set(response.json()["error"]) == {"code", "message", "details"}


def test_draft_rejects_invalid_sign_and_installments():
    base = dict(
        source_row_key="one",
        raw_date="01/10",
        description="Synthetic",
        amount_centavos=100,
        kind="purchase",
        source_page=1,
    )
    with pytest.raises(ValueError):
        DraftTransaction(**{**base, "kind": "refund"})
    with pytest.raises(ValueError):
        DraftTransaction(**base, installment_current=3, installment_total=2)
