# Runs inside Pyodide after packages and wheels are installed and the backend sources
# are written under /home/pyodide/backend. Shared by the Node and browser runners.
import json
import sys
import time

sys.path.insert(0, "/home/pyodide/backend")


def parse_fixture(pdf_bytes: bytes) -> dict:
    t0 = time.perf_counter()
    from app.imports.adapters.itau import parse_itau_pdf_bytes

    t1 = time.perf_counter()
    draft = parse_itau_pdf_bytes(bytes(pdf_bytes), source_key="layout-exercise.pdf")
    t2 = time.perf_counter()
    return {
        "draft_json": draft.model_dump_json(indent=2),
        "import_ms": round((t1 - t0) * 1000),
        "parse_ms": round((t2 - t1) * 1000),
    }


def migrate_and_touch(db_path: str) -> dict:
    """Run every Alembic migration on db_path with the app's own engine factory, then
    record one synthetic marker row so a later page load can check persistence."""
    import sqlite3
    from pathlib import Path

    from alembic import command
    from alembic.config import Config
    from sqlalchemy import inspect, text

    from app.storage.database import make_engine

    t0 = time.perf_counter()
    engine = make_engine(Path(db_path))
    cfg = Config("/home/pyodide/backend/alembic.ini")
    cfg.set_main_option("script_location", "/home/pyodide/backend/migrations")
    cfg.attributes["engine"] = engine
    command.upgrade(cfg, "head")
    t1 = time.perf_counter()
    with engine.begin() as conn:
        version = conn.execute(text("select version_num from alembic_version")).scalar_one()
        journal = conn.execute(text("pragma journal_mode")).scalar_one()
        fks = conn.execute(text("pragma foreign_keys")).scalar_one()
        conn.execute(
            text(
                "insert into categories (id, name) values (:id, :name)"
            ),
            {"id": f"spike-{int(time.time() * 1000)}", "name": f"SINTETICO spike {time.time()}"},
        )
        count = conn.execute(
            text("select count(*) from categories where id like 'spike-%'")
        ).scalar_one()
    tables = sorted(inspect(engine).get_table_names())
    engine.dispose()
    return {
        "alembic_head": version,
        "journal_mode": journal,
        "foreign_keys": fks,
        "tables": tables,
        "spike_rows": count,
        "migrate_ms": round((t1 - t0) * 1000),
        "sqlite_version": sqlite3.sqlite_version,
    }


def versions() -> str:
    import importlib.metadata as md

    names = ["pdfplumber", "pdfminer.six", "pydantic", "pydantic_core", "SQLAlchemy",
             "alembic", "cryptography", "Mako"]
    out = {}
    for n in names:
        try:
            out[n] = md.version(n)
        except md.PackageNotFoundError:
            out[n] = None
    out["python"] = sys.version.split()[0]
    return json.dumps(out)
