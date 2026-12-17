"""D18 similar merchants: variants, suggestions and confirmed batch classification.

Synthetic descriptions only, shaped like the printed variants (spacing, "-CT" cuts,
processor prefixes, dates and terminal numbers in bank memos).
"""

from datetime import date

import pytest
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.finance.merchants import merchant_key
from app.finance.similar import CONTAINED, EXACT, merchant_family, preselect, similarity
from app.storage.models import BankTransaction, MerchantCategory, MerchantTreatment
from tests.test_bank_reports import add_bank_row, client, engine  # noqa: F401 (fixtures)


def score(a: str, b: str) -> float:
    return similarity(merchant_family(merchant_key(a)), merchant_family(merchant_key(b)))


@pytest.mark.parametrize(("a", "b"), [
    ("Farmacia Sintetica", "FarmaciaSintetica"),
    ("Farmacia Sintetica", "Farmacia Sintetica -CT"),
    ("IFD*Lanche Sintetico", "Lanche Sintetico"),
    ("PG *Entrega Sintetica", "PG*ENTREGASINTETICA"),
    ("RSCSS PADARIA SINT0611", "Padaria Sint-CT"),
    ("SAQUE BANCO24H 111111111", "SAQUE BANCO24H 222222222"),
    ("PIX TRANSF FULANA03 11", "PIX TRANSF FULANA17 12"),
    ("PIX QRS LOJA SINT21 11", "PIX QRS LOJA SINT20 11"),
    ("DA OPERADORA SINT 123456", "DA OPERADORA SINT 654321"),
    ("Estorno Loja Sintetica", "Loja Sintetica"),
])
def test_variants_are_exact_or_contained(a, b):
    assert score(a, b) >= CONTAINED
    assert preselect(score(a, b))


def test_truncated_names_match_fuzzily_but_are_not_preselected():
    # "-CT" replaces letters in the middle of the printed name.
    s = score("MERCADO SINTETICOMANGABEIRAS", "MERCADO SINTETICOMA-CTEIRAS")
    assert 0 < s < CONTAINED and not preselect(s)


@pytest.mark.parametrize(("a", "b"), [
    # Same club, different counters: complete names that only end differently.
    ("MEP*CLUBE SINT Unidade II Res", "MEP*CLUBE SINT Unidade II Pis"),
    # People are never matched by similar names, only the identical printed name.
    ("PIX TRANSF MARCELA05 10", "PIX TRANSF MARCELO14 10"),
    # A person and a card merchant with the same word are different kinds.
    ("PIX TRANSF FULANO 01 10", "IFD*FULANO RESTAURANTE"),
    # Payment forms are not the payee.
    ("PAG BOLETO ESCOLA SINTETICA", "PAG BOLETO CONDOMINIO SINTETICO"),
    ("Restaurante Sabor Sint", "Restaurante Mar Sint"),
])
def test_different_merchants_are_not_similar(a, b):
    assert score(a, b) == 0


def test_exact_scores_one():
    assert score("Loja Sintetica", "LOJA  SINTETICA") == EXACT


def _similar(client, key, **extra):  # noqa: F811
    return client.post("/api/merchant-similar", json={"merchant_key": key, **extra})


def test_similar_endpoint_suggests_from_reviewed_variant(client, engine):  # noqa: F811
    with Session(engine) as db, db.begin():
        add_bank_row(db, 30, date(2026, 12, 2), -1500, "PIX TRANSF FARMACI02 12")
        add_bank_row(db, 31, date(2026, 12, 9), -2500, "PIX TRANSF FARMACI09 12")
        add_bank_row(db, 32, date(2026, 12, 16), -3500, "PIX TRANSF FARMACI16 12")
    first = merchant_key("PIX TRANSF FARMACI02 12")
    # Nothing reviewed yet: similar merchants, no suggestion.
    body = _similar(client, first).json()
    assert body["suggestion"] is None
    assert [m["merchant_key"] for m in body["merchants"]] == [
        merchant_key("PIX TRANSF FARMACI16 12"), merchant_key("PIX TRANSF FARMACI09 12")]
    assert all(m["score"] == 1.0 and m["preselected"] for m in body["merchants"])

    # The owner classifies one, and confirms one similar merchant in the same request.
    resp = client.post("/api/merchant-classifications", json={
        "merchant_key": first, "category_id": "services", "treatment": "expense",
        "also_merchant_keys": [merchant_key("PIX TRANSF FARMACI09 12"), first],
    })
    assert resp.status_code == 200
    assert resp.json()["merchants_updated"] == 2
    assert resp.json()["affected_bank_transactions"] == 2

    # The remaining variant now gets a suggestion based on a reviewed one.
    rest = _similar(client, merchant_key("PIX TRANSF FARMACI16 12")).json()
    assert rest["suggestion"]["category_id"] == "services"
    assert rest["suggestion"]["treatment"] == "expense"
    assert rest["suggestion"]["based_on_description"].startswith("PIX TRANSF FARMACI")
    assert all(not m["preselected"] for m in rest["merchants"])  # both already reviewed
    with Session(engine) as db:
        assert db.get(MerchantCategory, merchant_key("PIX TRANSF FARMACI16 12")) is None


def test_batch_treatment_skips_card_only_similar_merchants(client, engine):  # noqa: F811
    with Session(engine) as db, db.begin():
        add_bank_row(db, 40, date(2026, 12, 11), -5000, "LOJA EXEMPLO-CT")
    resp = client.post("/api/merchant-classifications", json={
        "merchant_key": merchant_key("LOJA EXEMPLO-CT"), "treatment": "transfer",
        "also_merchant_keys": ["loja exemplo"],
    }).json()
    # "loja exemplo" has card rows only: a treatment-only choice does not reach it.
    assert resp["affected_bank_transactions"] == 1 and resp["affected_card_transactions"] == 0
    with Session(engine) as db:
        assert db.get(MerchantTreatment, "loja exemplo") is None


def test_batch_is_atomic_and_validates_keys(client, engine):  # noqa: F811
    resp = client.post("/api/merchant-classifications", json={
        "merchant_key": "loja exemplo", "category_id": "groceries",
        "also_merchant_keys": ["sem lancamentos"],
    })
    assert resp.status_code == 404
    with Session(engine) as db:
        assert db.get(MerchantCategory, "loja exemplo") is None
        assert set(db.scalars(select(BankTransaction.category_id))) == {"unassigned"}


def test_similar_endpoint_errors(client):  # noqa: F811
    assert _similar(client, "sem lancamentos").status_code == 404
    assert _similar(client, "").status_code == 422
    del client.headers["X-CSRF-Token"]
    assert _similar(client, "loja exemplo").status_code == 403


def test_unassigned_is_never_suggested(client, engine):  # noqa: F811
    with Session(engine) as db, db.begin():
        add_bank_row(db, 50, date(2026, 12, 3), -1000, "PIX TRANSF BELTRAN03 12")
        add_bank_row(db, 51, date(2026, 12, 8), -1000, "PIX TRANSF BELTRAN08 12")
    # Reviewed for treatment only: its category stays "unassigned".
    client.post("/api/merchant-classifications", json={
        "merchant_key": merchant_key("PIX TRANSF BELTRAN03 12"), "treatment": "transfer"})
    body = _similar(client, merchant_key("PIX TRANSF BELTRAN08 12")).json()
    assert body["suggestion"] is None
    assert body["merchants"][0]["reviewed"] is True
