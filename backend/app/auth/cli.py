import getpass
import sys
from datetime import UTC, datetime

from sqlalchemy.orm import Session

from app.auth.passwords import hash_password
from app.auth.sessions import revoke_all_sessions
from app.storage.database import make_engine
from app.storage.models import OwnerCredential

MIN_PASSWORD_LENGTH = 12


def set_owner_password(db: Session, password: str) -> None:
    """Set or rotate the singleton owner credential and revoke existing sessions."""
    if len(password) < MIN_PASSWORD_LENGTH:
        raise ValueError(f"Password must be at least {MIN_PASSWORD_LENGTH} characters")
    digest = hash_password(password)
    now = datetime.now(UTC)
    existing = db.get(OwnerCredential, 1)
    if existing is None:
        db.add(OwnerCredential(id=1, password_hash=digest, updated_at=now))
    else:
        existing.password_hash = digest
        existing.updated_at = now
    db.commit()
    revoke_all_sessions(db, now=now)


def main() -> int:
    if len(sys.argv) > 1:
        print("Do not pass passwords as command-line arguments.", file=sys.stderr)
        return 2

    if sys.stdin.isatty():
        password = getpass.getpass("Owner password (min 12 chars): ")
        confirm = getpass.getpass("Confirm owner password: ")
        if password != confirm:
            print("Passwords do not match.", file=sys.stderr)
            return 1
    else:
        password = sys.stdin.readline().rstrip("\r\n")

    engine = make_engine()
    with Session(engine) as db:
        try:
            set_owner_password(db, password)
        except ValueError as exc:
            print(str(exc), file=sys.stderr)
            return 1
    print("Owner credential updated.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
