"""Load only the repository-owned synthetic fixture; never accepts an input path."""

import json
from datetime import date
from pathlib import Path

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.finance.merchants import merchant_key
from app.storage.database import make_engine
from app.storage.models import Account, Card, Cardholder, Category, Statement, Transaction

FIXTURE = Path(__file__).resolve().parents[1] / "tests/fixtures/synthetic/ledger.json"


def seed(engine):
    fixture = json.loads(FIXTURE.read_text(encoding="utf-8"))
    if fixture.get("synthetic") is not True:
        raise ValueError("Demo fixture must be synthetic")
    with Session(engine) as session, session.begin():
        if session.scalar(select(Account.id).limit(1)):
            raise ValueError("Demo database is not empty; refusing to overwrite existing data")
        for model, records in [
            (Account, [fixture["account"]]),
            (Cardholder, fixture["cardholders"]),
            (Category, fixture["categories"]),
            (Card, fixture["cards"]),
            (Statement, fixture["statements"]),
            (Transaction, fixture["transactions"]),
        ]:
            for record in records:
                values = dict(record)
                for field in ("due_date", "purchase_date"):
                    if values.get(field):
                        values[field] = date.fromisoformat(values[field])
                if model is Transaction:
                    values["merchant_key"] = merchant_key(values["description"])
                session.add(model(**values))
            session.flush()


if __name__ == "__main__":
    seed(make_engine())
    print("Synthetic demo loaded. Use the owner setup command before signing in.")
