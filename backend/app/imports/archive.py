"""Immutable original-PDF archive helpers."""

from __future__ import annotations

import os
import re
from pathlib import Path
from uuid import uuid4

_SHA256_RE = re.compile(r"^[0-9a-f]{64}$")
_ARCHIVE_KEY_RE = re.compile(r"^[0-9a-f]{64}\.pdf$")
_UNSAFE_FILENAME_CHARS_RE = re.compile(r"[^A-Za-z0-9._-]+")


def store_immutable_pdf(archive_dir: Path, sha256: str, data: bytes) -> str:
    """Persist PDF bytes under a content-addressed archive key without overwriting."""
    if not _SHA256_RE.fullmatch(sha256):
        raise ValueError("Invalid SHA-256 digest")

    archive_root = archive_dir.resolve()
    archive_root.mkdir(parents=True, exist_ok=True)
    archive_key = f"{sha256}.pdf"
    dest = archive_root / archive_key
    if dest.is_symlink():
        raise ValueError("Archive path escapes archive root")

    if dest.exists():
        return archive_key

    tmp_path = archive_root / f".tmp-{uuid4().hex}"
    try:
        with open(tmp_path, "wb") as fh:
            fh.write(data)
            fh.flush()
            os.fsync(fh.fileno())
        try:
            os.link(tmp_path, dest)
        except FileExistsError:
            if resolve_archived_pdf(archive_root, archive_key) is None:
                raise
    finally:
        if tmp_path.exists():
            tmp_path.unlink(missing_ok=True)

    return archive_key


def resolve_archived_pdf(archive_dir: Path, archive_key: str) -> Path | None:
    """Safely resolve an archive key to a regular file inside archive_dir."""
    if not _ARCHIVE_KEY_RE.fullmatch(archive_key):
        return None
    archive_root = archive_dir.resolve()
    candidate = archive_root / archive_key
    if not candidate.is_relative_to(archive_root):
        return None
    if candidate.is_symlink() or not candidate.is_file():
        return None
    return candidate


def safe_download_filename(original_filename: str) -> str:
    """Return a sanitized ASCII filename safe for Content-Disposition."""
    base = Path(original_filename).name
    cleaned = _UNSAFE_FILENAME_CHARS_RE.sub("_", base).strip("._")
    if not cleaned:
        cleaned = "document.pdf"
    if not cleaned.lower().endswith(".pdf"):
        cleaned = f"{cleaned}.pdf"
    return cleaned
