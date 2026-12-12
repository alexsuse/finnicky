from pathlib import Path

import pytest
from alembic import command
from alembic.config import Config
from fastapi.testclient import TestClient
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.auth.cli import set_owner_password
from app.finance.service import reapply_category_overrides
from app.main import create_app
from app.seed_demo import seed
from app.storage.database import make_engine
from app.storage.models import CategoryOverride, Transaction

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


def test_category_override_persistence_and_reporting_consistency(finance_db, auth_client):
    client, csrf = auth_client
    before = client.get("/api/months/2026-12").json()

    # d1 is 10000 centavos in groceries; move it to shopping
    resp = client.patch(
        "/api/transactions/d1/category",
        json={"category_id": "shopping"},
        headers={"X-CSRF-Token": csrf},
    )
    assert resp.status_code == 200
    body = resp.json()
    assert body["category_id"] == "shopping"
    assert body["transaction"]["id"] == "d1"
    assert body["transaction"]["category_id"] == "shopping"
    assert body["transaction"]["category"] == "Compras"

    # Durable override row exists
    with Session(finance_db) as db:
        override = db.get(CategoryOverride, "d1")
        assert override is not None
        assert override.category_id == "shopping"
        first_updated_at = override.updated_at

    # Second update upserts the same override row
    resp2 = client.patch(
        "/api/transactions/d1/category",
        json={"category_id": "services"},
        headers={"X-CSRF-Token": csrf},
    )
    assert resp2.status_code == 200
    assert resp2.json()["category_id"] == "services"

    with Session(finance_db) as db:
        overrides = db.scalars(select(CategoryOverride)).all()
        assert len(overrides) == 1
        assert overrides[0].category_id == "services"
        assert overrides[0].updated_at >= first_updated_at

        # Simulate reimport resetting extracted category, then reapplying overrides
        tx = db.get(Transaction, "d1")
        tx.category_id = "groceries"
        db.commit()
        assert reapply_category_overrides(db, statement_id="dec") == 1
        assert db.get(Transaction, "d1").category_id == "services"

    # Reporting detail and history reflect the change without altering total spending
    after = client.get("/api/months/2026-12").json()
    assert after["spending_centavos"] == before["spending_centavos"]
    assert after["statement_amount_due_centavos"] == before["statement_amount_due_centavos"]

    before_cats = {c["id"]: c["amount_centavos"] for c in before["categories"]}
    after_cats = {c["id"]: c["amount_centavos"] for c in after["categories"]}
    assert after_cats["groceries"] == before_cats["groceries"] - 10000
    assert after_cats["services"] == before_cats["services"] + 10000

    history = client.get("/api/months").json()["months"]
    dec_point = next(m for m in history if m["month"] == "2026-12")
    assert dec_point["spending_centavos"] == before["spending_centavos"]
    assert {c["id"]: c["amount_centavos"] for c in dec_point["categories"]} == after_cats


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


def test_finance_404_and_422_validation(auth_client):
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

    # 422 on unknown holder_id
    assert (
        client.patch(
            "/api/cards/card-a/cardholder",
            json={"holder_id": "nonexistent"},
            headers=headers,
        ).status_code
        == 422
    )
