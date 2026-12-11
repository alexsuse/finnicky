"""Synthetic database and archive backup acceptance tests."""

import sqlite3
from contextlib import closing

import pytest

from app.ops.backup import BackupError, create_backup, restore_backup


def test_encrypted_backup_restores_records_and_sources(tmp_path):
    database = tmp_path / "live.sqlite3"
    archive = tmp_path / "archive"
    archive.mkdir()
    source = archive / "source-001.pdf"
    source.write_bytes(b"SYNTHETIC PDF fixture bytes\n")
    with closing(sqlite3.connect(database)) as conn:
        conn.execute("PRAGMA journal_mode=WAL")
        conn.execute("CREATE TABLE synthetic_transactions (id TEXT, centavos INTEGER)")
        conn.executemany(
            "INSERT INTO synthetic_transactions VALUES (?, ?)",
            [("purchase", 12345), ("refund", -2345), ("fee", 100)],
        )
        conn.commit()
    backup = tmp_path / "backup.enc"
    create_backup(database, archive, backup, "synthetic-test-passphrase")
    assert b"SYNTHETIC PDF" not in backup.read_bytes()
    assert b"synthetic_transactions" not in backup.read_bytes()
    with pytest.raises(BackupError, match="Wrong passphrase"):
        restore_backup(backup, tmp_path / "wrong", "incorrect")
    assert not (tmp_path / "wrong").exists()
    damaged = tmp_path / "damaged.enc"
    contents = bytearray(backup.read_bytes())
    contents[len(contents) // 2] ^= 1
    damaged.write_bytes(contents)
    with pytest.raises(BackupError, match="damaged backup"):
        restore_backup(damaged, tmp_path / "damaged-restore", "synthetic-test-passphrase")
    assert not (tmp_path / "damaged-restore").exists()
    destination = tmp_path / "restored"
    restore_backup(backup, destination, "synthetic-test-passphrase")
    with closing(sqlite3.connect(destination / "database.sqlite3")) as conn:
        assert conn.execute(
            "SELECT COUNT(*), SUM(centavos) FROM synthetic_transactions"
        ).fetchone() == (3, 10100)
        assert conn.execute(
            "SELECT id, centavos FROM synthetic_transactions ORDER BY id"
        ).fetchall() == [("fee", 100), ("purchase", 12345), ("refund", -2345)]
    assert (destination / "archive" / "source-001.pdf").read_bytes() == source.read_bytes()
    with pytest.raises(BackupError, match="must not exist"):
        restore_backup(backup, destination, "synthetic-test-passphrase")
