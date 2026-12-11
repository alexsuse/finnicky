"""Encrypted, authenticated backup of SQLite and immutable source files."""

import getpass
import hashlib
import json
import os
import sqlite3
import tempfile
import zipfile
from argparse import ArgumentParser
from contextlib import closing
from pathlib import Path, PurePosixPath

from cryptography.exceptions import InvalidTag
from cryptography.hazmat.primitives import hashes
from cryptography.hazmat.primitives.ciphers import Cipher, algorithms, modes
from cryptography.hazmat.primitives.kdf.pbkdf2 import PBKDF2HMAC

MAGIC = b"FINNICKY-BACKUP-1\n"
SALT_SIZE = 16
NONCE_SIZE = 12
TAG_SIZE = 16
KDF_ITERATIONS = 600_000
CHUNK = 1024 * 1024


class BackupError(ValueError):
    """A backup is invalid or cannot be safely restored."""


def _key(passphrase: str, salt: bytes) -> bytes:
    if not passphrase:
        raise BackupError("A nonempty passphrase is required")
    return PBKDF2HMAC(
        algorithm=hashes.SHA256(), length=32, salt=salt, iterations=KDF_ITERATIONS
    ).derive(passphrase.encode("utf-8"))


def _copy_hash(source, target) -> str:
    digest = hashlib.sha256()
    while chunk := source.read(CHUNK):
        target.write(chunk)
        digest.update(chunk)
    return digest.hexdigest()


def _archive_files(archive: Path) -> list[Path]:
    if not archive.is_dir() or archive.is_symlink():
        raise BackupError("Archive must be a real directory")
    files = []
    for root, dirs, names in os.walk(archive, followlinks=False):
        for name in dirs + names:
            path = Path(root) / name
            if path.is_symlink():
                raise BackupError("Archive cannot contain symbolic links")
            if not path.is_file() and not path.is_dir():
                raise BackupError("Archive contains an unsupported file type")
            if path.is_file():
                files.append(path)
    return sorted(files)


def create_backup(database: Path, archive: Path, output: Path, passphrase: str) -> None:
    """Write one encrypted backup; never overwrite an existing output."""
    database, archive, output = Path(database), Path(archive), Path(output)
    if not database.is_file() or database.is_symlink():
        raise BackupError("Database must be an existing SQLite file")
    files = _archive_files(archive)
    if output.exists():
        raise BackupError("Backup output already exists")
    if output.resolve().is_relative_to(archive.resolve()):
        raise BackupError("Backup output cannot be inside the source archive")
    salt, nonce = os.urandom(SALT_SIZE), os.urandom(NONCE_SIZE)
    key = _key(passphrase, salt)
    output.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=output.parent) as workspace:
        snapshot = Path(workspace) / "database.sqlite3"
        bundle = Path(workspace) / "bundle.zip"
        encrypted = Path(workspace) / "encrypted"
        database_uri = f"file:{database.resolve().as_posix()}?mode=ro"
        with closing(sqlite3.connect(database_uri, uri=True)) as src:
            with closing(sqlite3.connect(snapshot)) as dst:
                src.backup(dst)
        manifest = {"version": 1, "files": {}}
        with zipfile.ZipFile(bundle, "w", compression=zipfile.ZIP_DEFLATED) as zip_out:
            with snapshot.open("rb") as src, zip_out.open("database.sqlite3", "w") as dst:
                manifest["files"]["database.sqlite3"] = _copy_hash(src, dst)
            for path in files:
                before = path.stat()
                name = "archive/" + path.relative_to(archive).as_posix()
                with path.open("rb") as src, zip_out.open(name, "w") as dst:
                    manifest["files"][name] = _copy_hash(src, dst)
                after = path.stat()
                if (before.st_size, before.st_mtime_ns) != (after.st_size, after.st_mtime_ns):
                    raise BackupError("Archive changed during backup; retry with imports paused")
            zip_out.writestr("manifest.json", json.dumps(manifest, sort_keys=True))
        encryptor = Cipher(algorithms.AES(key), modes.GCM(nonce)).encryptor()
        encryptor.authenticate_additional_data(MAGIC + salt + nonce)
        with bundle.open("rb") as src, encrypted.open("xb") as dst:
            dst.write(MAGIC + salt + nonce)
            while chunk := src.read(CHUNK):
                dst.write(encryptor.update(chunk))
            dst.write(encryptor.finalize())
            dst.write(encryptor.tag)
        # Exclusive creation prevents replacing a previous backup.
        created_output = False
        try:
            with encrypted.open("rb") as src, output.open("xb") as dst:
                created_output = True
                while chunk := src.read(CHUNK):
                    dst.write(chunk)
        except OSError:
            if created_output:
                output.unlink()
            raise


def restore_backup(source: Path, destination: Path, passphrase: str) -> None:
    """Authenticate and restore to a location that does not already exist."""
    source, destination = Path(source), Path(destination)
    if destination.exists():
        raise BackupError("Restore destination must not exist")
    if not source.is_file() or source.is_symlink():
        raise BackupError("Backup must be an existing regular file")
    size = source.stat().st_size
    header_size = len(MAGIC) + SALT_SIZE + NONCE_SIZE
    if size < header_size + TAG_SIZE:
        raise BackupError("Invalid backup format")
    with source.open("rb") as encrypted:
        header = encrypted.read(header_size)
        if not header.startswith(MAGIC):
            raise BackupError("Invalid backup format")
        salt = header[len(MAGIC) : len(MAGIC) + SALT_SIZE]
        nonce = header[-NONCE_SIZE:]
        encrypted.seek(size - TAG_SIZE)
        tag = encrypted.read(TAG_SIZE)
        decryptor = Cipher(
            algorithms.AES(_key(passphrase, salt)), modes.GCM(nonce, tag)
        ).decryptor()
        decryptor.authenticate_additional_data(header)
        destination.parent.mkdir(parents=True, exist_ok=True)
        with tempfile.TemporaryDirectory(dir=destination.parent) as workspace:
            bundle = Path(workspace) / "bundle.zip"
            encrypted.seek(header_size)
            remaining = size - header_size - TAG_SIZE
            with bundle.open("xb") as plain:
                while remaining:
                    chunk = encrypted.read(min(CHUNK, remaining))
                    if not chunk:
                        raise BackupError("Truncated backup")
                    plain.write(decryptor.update(chunk))
                    remaining -= len(chunk)
                try:
                    plain.write(decryptor.finalize())
                except InvalidTag as exc:
                    raise BackupError("Wrong passphrase or damaged backup") from exc
            restored = Path(workspace) / "restored"
            restored.mkdir()
            (restored / "archive").mkdir()
            try:
                with zipfile.ZipFile(bundle) as zip_in:
                    manifest = json.loads(zip_in.read("manifest.json"))
                    expected = manifest["files"]
                    if manifest["version"] != 1 or not isinstance(expected, dict):
                        raise BackupError("Unsupported backup manifest")
                    names = set(zip_in.namelist())
                    if (
                        len(names) != len(zip_in.namelist())
                        or names != set(expected) | {"manifest.json"}
                    ):
                        raise BackupError("Backup manifest does not match bundle")
                    if "database.sqlite3" not in expected:
                        raise BackupError("Backup has no database")
                    for name in expected:
                        pure = PurePosixPath(name)
                        if (
                            pure.is_absolute()
                            or ".." in pure.parts
                            or name != "database.sqlite3" and pure.parts[0] != "archive"
                            or "\\" in name
                        ):
                            raise BackupError("Unsafe backup path")
                        target = restored / Path(*pure.parts)
                        target.parent.mkdir(parents=True, exist_ok=True)
                        with zip_in.open(name) as src, target.open("xb") as dst:
                            digest = _copy_hash(src, dst)
                        if digest != expected[name]:
                            raise BackupError("Backup file checksum mismatch")
            except (zipfile.BadZipFile, KeyError, TypeError, json.JSONDecodeError) as exc:
                raise BackupError("Invalid backup contents") from exc
            db = restored / "database.sqlite3"
            with closing(sqlite3.connect(f"file:{db.as_posix()}?mode=ro", uri=True)) as conn:
                if conn.execute("PRAGMA integrity_check").fetchone()[0] != "ok":
                    raise BackupError("Restored database failed integrity check")
            restored.rename(destination)


def main() -> None:
    parser = ArgumentParser(description="Encrypted Finnicky backup and restore")
    commands = parser.add_subparsers(dest="command", required=True)
    backup = commands.add_parser("create")
    backup.add_argument("--database", type=Path, required=True)
    backup.add_argument("--archive", type=Path, required=True)
    backup.add_argument("--output", type=Path, required=True)
    restore = commands.add_parser("restore")
    restore.add_argument("--input", type=Path, required=True)
    restore.add_argument("--destination", type=Path, required=True)
    args = parser.parse_args()
    passphrase = getpass.getpass("Backup passphrase: ")
    try:
        if args.command == "create":
            create_backup(args.database, args.archive, args.output, passphrase)
        else:
            restore_backup(args.input, args.destination, passphrase)
    except (BackupError, OSError, sqlite3.Error) as exc:
        parser.exit(1, f"Backup operation failed: {exc}\n")


if __name__ == "__main__":
    main()
