"""Encrypted private fixture bundle (D20).

Real statements may enter the repository only as one AES-256-GCM encrypted file,
``tests/fixtures/private/bundle.fpf``. The key is a random 32-byte file kept outside the
repository; it is never derived from a passphrase, so the ciphertext cannot be attacked
offline with guesses. Decrypted contents live only in memory or in pytest's temporary
directory, and nothing here prints document contents, amounts or names: commands report
counts, and comparisons report the paths of mismatched values, never the values.

Usage, from ``backend``::

    python -m tests.private_bundle keygen
    python -m tests.private_bundle baseline --source <dir> --output <expectations.json>
    python -m tests.private_bundle pack --source <dir> --expectations <expectations.json>
    python -m tests.private_bundle check

``<dir>`` holds the real PDF bills and OFX statements. Keep ``<expectations.json>``
outside the repository (for example under the ignored ``data/`` folder).
"""

from __future__ import annotations

import io
import json
import os
import secrets
import tempfile
import zipfile
from argparse import ArgumentParser
from pathlib import Path, PurePosixPath
from urllib.parse import quote

from cryptography.exceptions import InvalidTag
from cryptography.hazmat.primitives.ciphers.aead import AESGCM

MAGIC = b"FINNICKY-PRIVATE-FIXTURES-1\n"
NONCE_SIZE = 12
KEY_ENV = "FINNICKY_PRIVATE_FIXTURES_KEY"
OPT_IN_ENV = "FINNICKY_PRIVATE_TESTS"
BUNDLE_ENV = "FINNICKY_PRIVATE_FIXTURES_BUNDLE"
DEFAULT_KEY = Path.home() / ".finnicky-local" / "private-fixtures.key"
DEFAULT_BUNDLE = Path(__file__).parent / "fixtures" / "private" / "bundle.fpf"
DOCUMENT_SUFFIXES = {".pdf", ".ofx"}
PASSWORD = "private-fixture-test-password"


class BundleError(ValueError):
    """The bundle or its key is missing, malformed or does not authenticate."""


# --- key and encryption --------------------------------------------------------------


def key_path() -> Path:
    return Path(os.environ.get(KEY_ENV) or DEFAULT_KEY)


def bundle_path() -> Path:
    return Path(os.environ.get(BUNDLE_ENV) or DEFAULT_BUNDLE)


def load_key(path: Path | None = None) -> bytes:
    path = path or key_path()
    try:
        key = bytes.fromhex(path.read_text(encoding="ascii").strip())
    except (OSError, ValueError) as exc:
        raise BundleError("Private fixture key is missing or unreadable") from exc
    if len(key) != 32:
        raise BundleError("Private fixture key must be 32 bytes")
    return key


def create_key(path: Path) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    # "x" refuses to overwrite: replacing the key would orphan the committed bundle.
    with path.open("x", encoding="ascii") as handle:
        handle.write(secrets.token_hex(32) + "\n")


def encrypt(plaintext: bytes, key: bytes) -> bytes:
    nonce = secrets.token_bytes(NONCE_SIZE)
    return MAGIC + nonce + AESGCM(key).encrypt(nonce, plaintext, MAGIC)


def decrypt(blob: bytes, key: bytes) -> bytes:
    if not blob.startswith(MAGIC) or len(blob) < len(MAGIC) + NONCE_SIZE + 16:
        raise BundleError("Not a private fixture bundle")
    nonce = blob[len(MAGIC) : len(MAGIC) + NONCE_SIZE]
    try:
        return AESGCM(key).decrypt(nonce, blob[len(MAGIC) + NONCE_SIZE :], MAGIC)
    except InvalidTag as exc:
        raise BundleError("Bundle does not authenticate with this key") from exc


# --- bundle contents -----------------------------------------------------------------


def read_documents(source: Path) -> dict[str, bytes]:
    documents = {
        path.name: path.read_bytes()
        for path in sorted(source.iterdir())
        if path.is_file() and path.suffix.lower() in DOCUMENT_SUFFIXES
    }
    if not documents:
        raise BundleError("No .pdf or .ofx documents in the source folder")
    return documents


def pack(documents: dict[str, bytes], expectations: dict, key: bytes) -> bytes:
    missing = set(expectations.get("import_order", [])) ^ set(documents)
    if missing:
        raise BundleError(f"{len(missing)} documents differ from the expectations' import_order")
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w", zipfile.ZIP_DEFLATED) as archive:
        for name, data in sorted(documents.items()):
            archive.writestr(f"documents/{name}", data)
        archive.writestr("expectations.json", json.dumps(expectations, indent=2, sort_keys=True))
    return encrypt(buffer.getvalue(), key)


def unpack(blob: bytes, key: bytes) -> tuple[dict[str, bytes], dict]:
    with zipfile.ZipFile(io.BytesIO(decrypt(blob, key))) as archive:
        documents = {}
        for name in archive.namelist():
            parts = PurePosixPath(name).parts
            if len(parts) == 2 and parts[0] == "documents":
                documents[parts[1]] = archive.read(name)
        expectations = json.loads(archive.read("expectations.json"))
    return documents, expectations


# --- running the real import pipeline ------------------------------------------------


def run_import(documents: dict[str, bytes], order: list[str], workdir: Path) -> dict:
    """Upload every document through the API into a fresh database; return observations.

    The result holds statuses, warning codes and report totals. It is compared to the
    bundle's expectations and must never be printed.
    """
    from alembic import command
    from alembic.config import Config
    from fastapi.testclient import TestClient
    from sqlalchemy.orm import Session

    from app.auth.cli import set_owner_password
    from app.main import create_app
    from app.storage.database import make_engine

    engine = make_engine(workdir / "private.sqlite3")
    config = Config(str(Path(__file__).parents[1] / "alembic.ini"))
    config.attributes["engine"] = engine
    command.upgrade(config, "head")
    with Session(engine) as db:
        set_owner_password(db, PASSWORD)
    try:
        app = create_app(engine, import_config=(None, workdir / "archive", "itau"))
        with TestClient(app) as client:
            token = client.post("/api/auth/login", json={"password": PASSWORD}).json()
            headers = {"X-CSRF-Token": token["csrf_token"]}

            def upload(name: str) -> dict:
                response = client.post(
                    "/api/import-uploads",
                    content=documents[name],
                    headers={
                        **headers,
                        "Content-Type": "application/x-ofx"
                        if name.lower().endswith(".ofx")
                        else "application/pdf",
                        "X-Upload-Filename": quote(name, safe=""),
                    },
                )
                if response.status_code != 200:
                    raise BundleError(f"Upload returned HTTP {response.status_code}")
                (row,) = response.json()["files"]
                return row

            files, months = {}, set()
            for name in order:
                row = upload(name)
                files[name] = {
                    "status": row["status"],
                    "kind": row["document_kind"],
                    "warnings": sorted(w["code"] for w in row["warnings"]),
                    "report_months": sorted(row["report_months"]),
                }
                months.update(row["report_months"])
            reupload = {name: upload(name)["status"] for name in order}

            report = {}
            for month in sorted(months):
                card = client.get(f"/api/months/{month}")
                bank = client.get(f"/api/bank/months/{month}").json()
                overview = client.get(f"/api/overview/{month}").json()
                entry = {
                    "bank": {
                        k: bank[k]
                        for k in (
                            "income_centavos",
                            "expense_centavos",
                            "transfer_centavos",
                            "card_payment_centavos",
                            "net_centavos",
                        )
                    },
                    "bank_category_sum_centavos": sum(
                        c["amount_centavos"] for c in bank["categories"]
                    ),
                    "overview": {
                        k: overview[k]
                        for k in (
                            "card_spending_centavos",
                            "card_amount_due_centavos",
                            "bank_expense_centavos",
                            "spending_centavos",
                            "income_centavos",
                            "net_centavos",
                        )
                    },
                    "overview_category_sum_centavos": sum(
                        c["amount_centavos"] for c in overview["categories"]
                    ),
                    "overview_rows": _overview_rows(overview["transactions"]),
                    "bank_row_count": len(bank["transactions"]),
                    "card_payments": sorted(
                        (p["card_month"], p["amount_due_centavos"], p["paid_centavos"])
                        for p in overview["card_payments"]
                    ),
                }
                if card.status_code == 200:
                    detail = card.json()
                    entry["card"] = {
                        "statement_count": detail["statement_count"],
                        "amount_due_centavos": detail["statement_amount_due_centavos"],
                        "spending_centavos": detail["spending_centavos"],
                        "transaction_count": len(detail["transactions"]),
                        "card_count": len(detail["cards"]),
                    }
                    entry["card_breakdown_sums"] = {
                        key: sum(b["amount_centavos"] for b in detail[key])
                        for key in ("categories", "cardholders", "cards")
                    }
                report[month] = entry

            # The whole imported range as one period (D23); compared to the monthly sums.
            period = {}
            if report:
                params = {"from_month": min(report), "to_month": max(report)}
                combined = client.get("/api/overview", params=params)
                bank_period = client.get("/api/bank", params=params)
                period = {
                    "overview_status": combined.status_code,
                    "bank_status": bank_period.status_code,
                }
                if combined.status_code == 200:
                    body = combined.json()
                    period["overview"] = {
                        k: body[k]
                        for k in ("card_spending_centavos", "bank_expense_centavos",
                                  "spending_centavos", "income_centavos")
                    }
                    period["overview_category_sum_centavos"] = sum(
                        c["amount_centavos"] for c in body["categories"]
                    )
                if bank_period.status_code == 200:
                    body = bank_period.json()
                    period["bank"] = {
                        k: body[k] for k in ("income_centavos", "expense_centavos")
                    }
        return {"files": files, "reupload": reupload, "months": report, "period": period}
    finally:
        engine.dispose()


def _overview_rows(rows: list[dict]) -> dict:
    """Integrated-month invariants: sums by effect, counts and date order."""
    dates = [r["occurred_on"] for r in rows]
    dated = [d for d in dates if d is not None]
    return {
        "spending_centavos": -sum(r["amount_centavos"] for r in rows if r["effect"] == "spending"),
        "income_centavos": sum(r["amount_centavos"] for r in rows if r["effect"] == "income"),
        "card_count": sum(r["source"] == "card" for r in rows),
        "bank_count": sum(r["source"] == "bank" for r in rows),
        "ordered": dated == sorted(dated) and dates[: len(dated)] == dated,
    }


def expectations_from(observed: dict, order: list[str]) -> dict:
    """Freeze a reviewed run as the regression baseline stored inside the bundle."""
    return {
        "import_order": order,
        "files": observed["files"],
        "months": {
            month: {k: v for k, v in entry.items() if k in ("card", "bank", "overview")}
            for month, entry in observed["months"].items()
        },
    }


def mismatched_paths(expected, actual, path: str = "") -> list[str]:
    """Paths where ``actual`` differs from ``expected``. Values are never included."""
    if isinstance(expected, dict) and isinstance(actual, dict):
        paths = []
        for key in sorted(set(expected) | set(actual), key=str):
            child = f"{path}.{key}" if path else str(key)
            if key not in expected or key not in actual:
                paths.append(child + " (missing)")
            else:
                paths.extend(mismatched_paths(expected[key], actual[key], child))
        return paths
    if isinstance(expected, (list, tuple)) and isinstance(actual, (list, tuple)):
        expected = [list(x) if isinstance(x, tuple) else x for x in expected]
        actual = [list(x) if isinstance(x, tuple) else x for x in actual]
    return [] if expected == actual else [path or "(root)"]


# --- command line --------------------------------------------------------------------


def _main(argv: list[str] | None = None) -> int:
    parser = ArgumentParser(
        prog="python -m tests.private_bundle", description=__doc__.split("\n")[0]
    )
    sub = parser.add_subparsers(dest="command", required=True)
    sub.add_parser("keygen", help="create a new random key at the key path")
    baseline = sub.add_parser("baseline", help="import a folder and write expectations")
    baseline.add_argument("--source", type=Path, required=True)
    baseline.add_argument("--output", type=Path, required=True)
    baseline.add_argument(
        "--order", nargs="*", help="import order (default: OFX first, then by filename)"
    )
    packer = sub.add_parser("pack", help="encrypt documents and expectations into the bundle")
    packer.add_argument("--source", type=Path, required=True)
    packer.add_argument("--expectations", type=Path, required=True)
    packer.add_argument("--output", type=Path, default=None)
    checker = sub.add_parser("check", help="decrypt the bundle and report counts only")
    checker.add_argument("--bundle", type=Path, default=None)
    args = parser.parse_args(argv)

    if args.command == "keygen":
        path = key_path()
        create_key(path)
        print(f"Created key at {path}. Back it up separately from the repository.")
    elif args.command == "baseline":
        repo = Path(__file__).resolve().parents[2]
        if args.output.resolve().is_relative_to(repo) and "data" not in args.output.parts:
            raise BundleError("Write expectations outside the repository or under data/")
        documents = read_documents(args.source)
        order = args.order or sorted(
            documents, key=lambda n: (not n.lower().endswith(".ofx"), n)
        )
        with tempfile.TemporaryDirectory() as workdir:
            observed = run_import(documents, order, Path(workdir))
        args.output.write_text(
            json.dumps(expectations_from(observed, order), indent=2, sort_keys=True),
            encoding="utf-8",
        )
        statuses = [f["status"] for f in observed["files"].values()]
        print(
            f"Wrote expectations for {len(documents)} documents and "
            f"{len(observed['months'])} months; "
            f"{statuses.count('accepted')} accepted. Review them before packing."
        )
    elif args.command == "pack":
        expectations = json.loads(args.expectations.read_text(encoding="utf-8"))
        blob = pack(read_documents(args.source), expectations, load_key())
        args.output = args.output or bundle_path()
        args.output.parent.mkdir(parents=True, exist_ok=True)
        args.output.write_bytes(blob)
        print(f"Wrote {args.output} ({len(blob)} bytes).")
    elif args.command == "check":
        bundle = args.bundle or bundle_path()
        documents, expectations = unpack(bundle.read_bytes(), load_key())
        print(
            f"Bundle authenticates: {len(documents)} documents, "
            f"{len(expectations.get('months', {}))} expected months."
        )
    return 0


if __name__ == "__main__":
    raise SystemExit(_main())
