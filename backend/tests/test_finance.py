from pathlib import Path

import pytest
from alembic import command
from alembic.config import Config
from fastapi.testclient import TestClient
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.auth.cli import set_owner_password
from app.finance.merchants import merchant_key
from app.main import create_app
from app.seed_demo import seed
from app.storage.database import make_engine
from app.storage.models import MerchantCategory, Transaction

TEST_PASSPHRASE = "synthetic-finance-passphrase"


@pytest.fixture
def finance_db(tmp_path):
    engine = make_engine(tmp_path / "finance_test.sqlite3")
    config = Config(str(Path(__file__).parents[1] / "alembic.ini"))
    config.attributes["engine"] = engine
    command.upgrade(config, "head")
    seed(engine)
    with Session(engine) as db:
        set_owner_password(db, TEST_PASSPHRASE)
    yield engine
    engine.dispose()


@pytest.fixture
def auth_client(finance_db):
    client = TestClient(create_app(finance_db))
    resp = client.post("/api/auth/login", json={"password": TEST_PASSPHRASE})
    assert resp.status_code == 200
    csrf_token = resp.json()["csrf_token"]
    return client, csrf_token


def test_categories_and_cardholders_catalogs(auth_client):
    client, _ = auth_client

    cats = client.get("/api/categories")
    assert cats.status_code == 200
    cat_items = cats.json()["categories"]
    assert [c["id"] for c in cat_items] == [
        "shopping",
        "tax",
        "groceries",
        "unassigned",
        "services",
        "fees",
        "transport",
    ]

    holders = client.get("/api/cardholders")
    assert holders.status_code == 200
    assert holders.json()["cardholders"] == [
        {"id": "ana", "display_name": "Ana Exemplo"},
        {"id": "bruno", "display_name": "Bruno Exemplo"},
    ]


def _add_synthetic_tx(engine, tx_id: str, description: str, amount: int, kind: str) -> None:
    """Add a SYNTHETIC row to the December demo statement."""
    with Session(engine) as db, db.begin():
        db.add(
            Transaction(
                id=tx_id,
                statement_id="dec",
                card_id="card-a",
                source_row_key=f"synthetic-{tx_id}",
                raw_date="20/11",
                description=description,
                merchant_key=merchant_key(description),
                amount_centavos=amount,
                kind=kind,
                category_id="groceries",
                source_page=1,
            )
        )


def _categories(month: dict) -> dict:
    return {c["id"]: c["amount_centavos"] for c in month["categories"]}


def test_category_change_applies_to_merchant_across_statements(finance_db, auth_client):
    client, csrf = auth_client
    headers = {"X-CSRF-Token": csrf}
    # Same merchant key as "Mercado Exemplo" (o1 in October, d1 in December).
    _add_synthetic_tx(finance_db, "synthetic-refund", "  MERCADO  exemplo ", -1000, "refund")
    oct_before = client.get("/api/months/2026-10").json()
    dec_before = client.get("/api/months/2026-12").json()
    history_before = client.get("/api/months").json()["months"]

    resp = client.patch("/api/transactions/d1/category", json={"category_id": "shopping"},
                        headers=headers)
    assert resp.status_code == 200
    body = resp.json()
    assert body["merchant_key"] == "mercado exemplo"
    assert body["category_id"] == "shopping"
    assert body["affected_transactions"] == 3
    assert body["transaction"]["id"] == "d1"
    assert body["transaction"]["category_id"] == "shopping"
    assert body["transaction"]["category"] == "Compras"

    with Session(finance_db) as db:
        rule = db.get(MerchantCategory, "mercado exemplo")
        assert rule is not None and rule.category_id == "shopping"
        first_updated_at = rule.updated_at
        categories = dict(db.execute(select(Transaction.id, Transaction.category_id)).all())
    assert categories["o1"] == categories["d1"] == categories["synthetic-refund"] == "shopping"
    # A different merchant key (the bank's refund label) keeps its own category.
    assert categories["d5"] == "groceries"

    oct_after = client.get("/api/months/2026-10").json()
    dec_after = client.get("/api/months/2026-12").json()
    assert oct_after["spending_centavos"] == oct_before["spending_centavos"] == 10000
    assert dec_after["spending_centavos"] == dec_before["spending_centavos"]
    assert dec_after["statement_amount_due_centavos"] == dec_before["statement_amount_due_centavos"]
    assert _categories(oct_after) == {"shopping": 8000, "transport": 2000}
    moved = 10000 - 1000  # d1 plus the synthetic refund
    assert _categories(dec_after)["groceries"] == _categories(dec_before)["groceries"] - moved
    assert _categories(dec_after)["shopping"] == _categories(dec_before)["shopping"] + moved
    assert all(
        row["category_id"] == "shopping"
        for row in dec_after["transactions"]
        if row["id"] in {"d1", "synthetic-refund"}
    )

    history_after = client.get("/api/months").json()["months"]
    assert [m["spending_centavos"] for m in history_after] == [
        m["spending_centavos"] for m in history_before
    ]
    by_month = {m["month"]: m for m in history_after}
    assert _categories(by_month["2026-10"]) == _categories(oct_after)
    assert _categories(by_month["2026-12"]) == _categories(dec_after)

    # Changing again from the October row upserts the same single rule.
    again = client.patch("/api/transactions/o1/category", json={"category_id": "services"},
                         headers=headers)
    assert again.status_code == 200
    assert again.json()["affected_transactions"] == 3
    with Session(finance_db) as db:
        rules = db.scalars(select(MerchantCategory)).all()
        assert [(r.merchant_key, r.category_id) for r in rules] == [
            ("mercado exemplo", "services")
        ]
        assert rules[0].updated_at >= first_updated_at
        assert db.get(Transaction, "d1").category_id == "services"


def test_duplicate_looking_purchases_share_the_merchant_rule(auth_client):
    client, csrf = auth_client
    resp = client.patch("/api/transactions/d3/category", json={"category_id": "services"},
                        headers={"X-CSRF-Token": csrf})
    assert resp.status_code == 200
    assert resp.json()["affected_transactions"] == 2
    dec = client.get("/api/months/2026-12").json()
    assert {row["id"]: row["category_id"] for row in dec["transactions"]
            if row["id"] in {"d3", "d4"}} == {"d3": "services", "d4": "services"}
    assert dec["spending_centavos"] == 41200


def test_cardholder_mapping_and_historical_reporting(auth_client):
    client, csrf = auth_client
    oct_before = client.get("/api/months/2026-10").json()
    dec_before = client.get("/api/months/2026-12").json()

    # Unassign card-b (previously bruno: 2000 in oct, 20700 in dec)
    unassign = client.patch(
        "/api/cards/card-b/cardholder",
        json={"holder_id": None},
        headers={"X-CSRF-Token": csrf},
    )
    assert unassign.status_code == 200
    assert unassign.json() == {
        "id": "card-b",
        "account_id": "demo-account",
        "last4": "2002",
        "holder_id": None,
        "cardholder": "Sem titular",
        "is_virtual": False,
    }

    oct_after = client.get("/api/months/2026-10").json()
    dec_after = client.get("/api/months/2026-12").json()
    assert oct_after["spending_centavos"] == oct_before["spending_centavos"]
    assert dec_after["spending_centavos"] == dec_before["spending_centavos"]

    oct_holders = {h["id"]: h["amount_centavos"] for h in oct_after["cardholders"]}
    assert oct_holders == {"ana": 8000, None: 2000}

    dec_unassigned = client.get("/api/months/2026-12?cardholder_id=unassigned").json()
    assert dec_unassigned["spending_centavos"] == 21200  # 20700 (card-b) + 500 (d8 fee)

    # Reassign card-b to ana
    reassign = client.patch(
        "/api/cards/card-b/cardholder",
        json={"holder_id": "ana"},
        headers={"X-CSRF-Token": csrf},
    )
    assert reassign.status_code == 200
    assert reassign.json()["holder_id"] == "ana"
    assert reassign.json()["cardholder"] == "Ana Exemplo"

    oct_reassigned = client.get("/api/months/2026-10").json()
    assert {h["id"]: h["amount_centavos"] for h in oct_reassigned["cardholders"]} == {"ana": 10000}
    assert {row["id"]: row["amount_centavos"] for row in oct_reassigned["cards"]} == {
        "card-a": 8000,
        "card-b": 2000,
    }
    history = client.get("/api/months?from_month=2026-10&to_month=2026-10").json()
    assert history["months"][0]["cards"] == oct_reassigned["cards"]

    edit_card = "/api/cards/card-b/cardholder"
    headers = {"X-CSRF-Token": csrf}
    ambiguous = client.patch(edit_card, json={"holder_id": "ana", "is_virtual": True},
                             headers=headers)
    assert ambiguous.status_code == 422
    virtual = client.patch(edit_card, json={"holder_id": None, "is_virtual": True}, headers=headers)
    assert virtual.json()["is_virtual"] is True
    oct_virtual = client.get("/api/months/2026-10").json()
    assert {"id": "card-b", "label": "Final 2002 · Cartão virtual", "amount_centavos": 2000} in (
        oct_virtual["cards"]
    )
    assert oct_virtual["spending_centavos"] == 10000


def test_finance_auth_and_csrf_enforcement(finance_db):
    anon = TestClient(create_app(finance_db))
    assert anon.get("/api/categories").status_code == 401
    assert anon.get("/api/cardholders").status_code == 401
    assert (
        anon.patch("/api/transactions/d1/category", json={"category_id": "shopping"}).status_code
        == 401
    )
    assert anon.patch("/api/cards/card-a/cardholder", json={"holder_id": None}).status_code == 401

    login = anon.post("/api/auth/login", json={"password": TEST_PASSPHRASE})
    csrf = login.json()["csrf_token"]

    # Missing CSRF token -> 403
    assert (
        anon.patch("/api/transactions/d1/category", json={"category_id": "shopping"}).status_code
        == 403
    )
    assert anon.patch("/api/cards/card-a/cardholder", json={"holder_id": None}).status_code == 403

    # Wrong CSRF token -> 403
    assert (
        anon.patch(
            "/api/transactions/d1/category",
            json={"category_id": "shopping"},
            headers={"X-CSRF-Token": "wrong"},
        ).status_code
        == 403
    )

    # Cross-origin header -> 403
    assert (
        anon.patch(
            "/api/cards/card-a/cardholder",
            json={"holder_id": None},
            headers={"X-CSRF-Token": csrf, "Origin": "https://evil.example"},
        ).status_code
        == 403
    )
    assert (
        anon.patch(
            "/api/transactions/d1/category",
            json={"category_id": "shopping"},
            headers={"X-CSRF-Token": csrf, "Origin": "https://evil.example"},
        ).status_code
        == 403
    )
    # Denied requests never create a merchant rule.
    with Session(finance_db) as db:
        assert db.scalars(select(MerchantCategory)).first() is None
        assert db.get(Transaction, "o1").category_id == "groceries"


def test_finance_404_and_422_validation(finance_db, auth_client):
    client, csrf = auth_client
    headers = {"X-CSRF-Token": csrf}

    # 404 on unknown transaction or card
    assert (
        client.patch(
            "/api/transactions/nonexistent/category",
            json={"category_id": "shopping"},
            headers=headers,
        ).status_code
        == 404
    )
    assert (
        client.patch(
            "/api/cards/nonexistent/cardholder",
            json={"holder_id": "ana"},
            headers=headers,
        ).status_code
        == 404
    )

    # 422 on unknown or empty category_id
    assert (
        client.patch(
            "/api/transactions/d1/category",
            json={"category_id": "nonexistent"},
            headers=headers,
        ).status_code
        == 422
    )
    assert (
        client.patch(
            "/api/transactions/d1/category",
            json={"category_id": ""},
            headers=headers,
        ).status_code
        == 422
    )
    # Rejected changes leave no rule and no recategorization behind.
    with Session(finance_db) as db:
        assert db.scalars(select(MerchantCategory)).first() is None
        assert db.get(Transaction, "d1").category_id == "groceries"

    # 422 on unknown holder_id
    assert (
        client.patch(
            "/api/cards/card-a/cardholder",
            json={"holder_id": "nonexistent"},
            headers=headers,
        ).status_code
        == 422
    )
