from pathlib import Path

from sqlalchemy import create_engine, event

ROOT = Path(__file__).resolve().parents[3]
DEMO_PATH = ROOT / "data" / "demo.sqlite3"


def make_engine(path: Path = DEMO_PATH):
    path.parent.mkdir(parents=True, exist_ok=True)
    engine = create_engine(
        f"sqlite:///{path.as_posix()}", connect_args={"check_same_thread": False}
    )

    @event.listens_for(engine, "connect")
    def configure(connection, _):
        connection.execute("PRAGMA foreign_keys=ON")
        connection.execute("PRAGMA journal_mode=WAL")
        connection.execute("PRAGMA busy_timeout=5000")

    return engine
