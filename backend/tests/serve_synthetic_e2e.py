"""Start an isolated loopback server for the Playwright acceptance test."""

import os
from pathlib import Path
from tempfile import TemporaryDirectory

import uvicorn
from alembic import command
from alembic.config import Config
from sqlalchemy.orm import Session

from app.auth.cli import set_owner_password
from app.main import create_app
from app.storage.database import make_engine


def main():
    with TemporaryDirectory(prefix="finnicky-synthetic-") as temp:
        root = Path(temp)
        inbox = root / "inbox"
        inbox.mkdir()
        fixture = Path(__file__).parent / "fixtures/synthetic/layout-exercise.pdf"
        (inbox / "synthetic-statement.pdf").write_bytes(fixture.read_bytes())
        engine = make_engine(root / "test.sqlite3")
        try:
            config = Config("alembic.ini")
            config.attributes["engine"] = engine
            command.upgrade(config, "head")
            with Session(engine) as db:
                set_owner_password(db, "synthetic-browser-test-password")
            app = create_app(engine, import_config=(inbox, root / "archive", "synthetic-e2e"))
            port = int(os.environ.get("FINNICKY_E2E_PORT", "8765"))
            uvicorn.run(app, host="127.0.0.1", port=port, access_log=False)
        finally:
            engine.dispose()


if __name__ == "__main__":
    main()
