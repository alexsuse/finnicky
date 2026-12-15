"""Creating categories from the categorization flow. Synthetic data only."""

import pytest
from alembic import command
from alembic.config import Config
from fastapi.testclient import TestClient
from sqlalchemy.orm import Session

from app.auth.cli import set_owner_password
from app.main import create_app
from app.storage.database import make_engine

PASSWORD = "synthetic-category-test-password"


@pytest.fixture
def client(tmp_path):
    engine = make_engine(tmp_path / "categories.sqlite3")
    config = Config("alembic.ini")
    config.attributes["engine"] = engine
    command.upgrade(config, "head")
    with Session(engine) as db:
        set_owner_password(db, PASSWORD)
    with TestClient(create_app(engine)) as client:
        csrf = client.post("/api/auth/login", json={"password": PASSWORD}).json()["csrf_token"]
        client.headers["X-CSRF-Token"] = csrf
        yield client
    engine.dispose()


def test_create_category_trims_spacing_and_is_listed(client):
    created = client.post("/api/categories", json={"name": "  Pets   e veterinário "})
    assert created.status_code == 201
    category = created.json()
    assert category["name"] == "Pets e veterinário"
    names = [c["name"] for c in client.get("/api/categories").json()["categories"]]
    assert "Pets e veterinário" in names


@pytest.mark.parametrize(
    "name", ["pets e veterinario", "PETS E VETERINÁRIO", "Pets  e Veterinário"]
)
def test_duplicate_names_are_rejected_ignoring_case_accents_and_spaces(client, name):
    assert client.post("/api/categories", json={"name": "Pets e veterinário"}).status_code == 201
    assert client.post("/api/categories", json={"name": name}).status_code == 409


def test_create_category_validation_and_csrf(client):
    assert client.post("/api/categories", json={"name": "   "}).status_code == 422
    assert client.post("/api/categories", json={"name": "x" * 101}).status_code == 422
    del client.headers["X-CSRF-Token"]
    assert client.post("/api/categories", json={"name": "Sem token"}).status_code == 403
