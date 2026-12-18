"""Encrypted private fixture bundle (D20).

PYTEST_DONT_REWRITE: assertion rewriting would print compared values on failure. The
private test reports only the paths of mismatched values, never the values themselves.

The synthetic tests below always run. The private test runs only when the owner opts in
with FINNICKY_PRIVATE_TESTS=1 and the bundle and its key are present.
"""

import json
import os
from pathlib import Path

import pytest

from tests import private_bundle as pb

SYNTHETIC = Path(__file__).parent / "fixtures" / "synthetic"


def _synthetic_documents() -> dict[str, bytes]:
    return {
        "synthetic-bank-statement.ofx": (SYNTHETIC / "synthetic-bank-statement.ofx").read_bytes(),
        "synthetic-layout-exercise.pdf": (SYNTHETIC / "layout-exercise.pdf").read_bytes(),
    }


def test_bundle_round_trip_and_authentication():
    key = bytes(range(32))
    documents = _synthetic_documents()
    expectations = {"import_order": sorted(documents), "files": {}, "months": {}}
    blob = pb.pack(documents, expectations, key)

    assert blob.startswith(pb.MAGIC)
    for data in documents.values():
        assert data[:64] not in blob
    assert pb.unpack(blob, key) == (documents, expectations)

    with pytest.raises(pb.BundleError):
        pb.unpack(blob, bytes(32))
    tampered = bytearray(blob)
    tampered[-1] ^= 1
    with pytest.raises(pb.BundleError):
        pb.unpack(bytes(tampered), key)


def test_pack_requires_expectations_for_every_document():
    with pytest.raises(pb.BundleError):
        pb.pack(_synthetic_documents(), {"import_order": ["other.pdf"]}, bytes(32))


def test_keygen_never_overwrites(tmp_path, monkeypatch):
    path = tmp_path / "private-fixtures.key"
    monkeypatch.setenv(pb.KEY_ENV, str(path))
    pb.create_key(path)
    key = pb.load_key()
    assert len(key) == 32
    with pytest.raises(FileExistsError):
        pb.create_key(path)
    assert pb.load_key() == key


def test_mismatch_report_names_paths_not_values():
    expected = {"months": {"2026-01": {"card": {"spending_centavos": 123456}}}, "a": [1, 2]}
    actual = {"months": {"2026-01": {"card": {"spending_centavos": 654321}}}, "a": (1, 2)}
    paths = pb.mismatched_paths(expected, actual)
    assert paths == ["months.2026-01.card.spending_centavos"]
    assert not any(digit in "".join(paths) for digit in ("123456", "654321"))


def test_baseline_harness_on_synthetic_documents(tmp_path):
    documents = _synthetic_documents()
    order = sorted(documents, key=lambda n: (not n.endswith(".ofx"), n))
    observed = pb.run_import(documents, order, tmp_path)
    expectations = pb.expectations_from(observed, order)

    assert {f["status"] for f in observed["files"].values()} == {"accepted"}
    assert set(observed["reupload"].values()) == {"duplicate"}
    assert _check_invariants(observed) == []
    assert pb.mismatched_paths(json.loads(json.dumps(expectations)), pb.expectations_from(
        observed, order
    )) == []


def _check_invariants(observed: dict) -> list[str]:
    """Report-level identities that must hold for any real data. Returns failing paths."""
    failures = []
    for index, (name, status) in enumerate(observed["reupload"].items()):
        # Identical bytes are never imported twice; a file that failed keeps reporting failed.
        first = observed["files"][name]["status"]
        if status != ("failed" if first == "failed" else "duplicate"):
            failures.append(f"reupload of document #{index}")
    for month, entry in observed["months"].items():
        if "card" in entry:
            for key, total in entry["card_breakdown_sums"].items():
                if total != entry["card"]["spending_centavos"]:
                    failures.append(f"{month}: card {key} breakdown != spending")
        bank, overview = entry["bank"], entry["overview"]
        if entry["bank_category_sum_centavos"] != bank["expense_centavos"]:
            failures.append(f"{month}: bank categories != expense")
        if bank["net_centavos"] != bank["income_centavos"] - bank["expense_centavos"]:
            failures.append(f"{month}: bank net != income - expense")
        combined = (overview["card_spending_centavos"] or 0) + (
            overview["bank_expense_centavos"] or 0
        )
        if overview["spending_centavos"] != combined:
            failures.append(f"{month}: combined spending != card + bank")
        if entry["overview_category_sum_centavos"] != overview["spending_centavos"]:
            failures.append(f"{month}: combined categories != spending")
        rows = entry["overview_rows"]
        if rows["spending_centavos"] != overview["spending_centavos"]:
            failures.append(f"{month}: integrated rows != combined spending")
        if rows["income_centavos"] != overview["income_centavos"]:
            failures.append(f"{month}: integrated rows != combined income")
        card_count = entry.get("card", {}).get("transaction_count", 0)
        if (rows["card_count"], rows["bank_count"]) != (card_count, entry["bank_row_count"]):
            failures.append(f"{month}: integrated rows miss card or bank rows")
        if not rows["ordered"]:
            failures.append(f"{month}: integrated rows out of date order")
    failures += _check_period(observed)
    return failures


def _check_period(observed: dict) -> list[str]:
    """The imported range as one period equals the sum of its months (D23)."""
    months, period = observed["months"], observed.get("period", {})
    if not months:
        return []
    if period.get("overview_status") != 200 or period.get("bank_status") != 200:
        return ["period: range request failed"]
    failures = []
    overview = period["overview"]
    for key in ("card_spending_centavos", "bank_expense_centavos", "spending_centavos",
                "income_centavos"):
        if overview[key] != sum(e["overview"][key] or 0 for e in months.values()):
            failures.append(f"period: overview {key} != sum of months")
    if period["overview_category_sum_centavos"] != overview["spending_centavos"]:
        failures.append("period: categories != spending")
    for key in ("income_centavos", "expense_centavos"):
        if period["bank"][key] != sum(e["bank"][key] for e in months.values()):
            failures.append(f"period: bank {key} != sum of months")
    return failures


def _private_bundle():
    if os.environ.get(pb.OPT_IN_ENV) != "1":
        pytest.skip(f"private fixtures run only with {pb.OPT_IN_ENV}=1")
    bundle = pb.bundle_path()
    if not bundle.is_file():
        pytest.skip("no private fixture bundle in this checkout")
    try:
        return pb.unpack(bundle.read_bytes(), pb.load_key())
    except pb.BundleError as exc:
        pytest.skip(str(exc))


def test_private_bundle_matches_expectations(tmp_path):
    documents, expectations = _private_bundle()
    observed = pb.run_import(documents, expectations["import_order"], tmp_path)

    failures = _check_invariants(observed)
    actual = pb.expectations_from(observed, expectations["import_order"])
    failures += pb.mismatched_paths(expectations, json.loads(json.dumps(actual)))
    if failures:
        # Document names may be private, so refer to documents by position only.
        names = {name: f"document #{i}" for i, name in enumerate(expectations["import_order"])}
        redacted = []
        for failure in failures:
            for name, label in names.items():
                failure = failure.replace(name, label)
            redacted.append(failure)
        pytest.fail(
            f"{len(redacted)} private fixture mismatches:\n" + "\n".join(redacted), pytrace=False
        )
