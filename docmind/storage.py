"""
docmind/storage.py
------------------
File-handling utilities for the upload pipeline (§6.3 steps 1–3).

Public API
----------
validate_upload(file_bytes, filename) -> None
    Checks extension, size (≤ 20 MB) and magic bytes.
    Raises ``ValueError`` with a human-readable message on any violation.

hash_file(file_bytes) -> str
    Returns the hex-encoded SHA-256 digest of the bytes.
    Used for duplicate detection (§6.3 step 2).

store_file(file_bytes, ext) -> pathlib.Path
    Writes the bytes to
        data/storage/resources/<year>/<uuid>.<ext>
    Creates directories as needed.
    Returns the path relative to the project root.
    (§6.3 step 3)

Notes
-----
- The caller's filename is **never** used as a path component; only the
  extension is carried forward.
- Size and magic-byte constants come from ``config`` so the limits are
  tuneable in one place.
"""

from __future__ import annotations

import hashlib
import pathlib
import uuid
from datetime import datetime, timezone

import config

# ---------------------------------------------------------------------------
# Allowed extensions and their required magic-byte signatures (§6.3 step 1)
# ---------------------------------------------------------------------------

# Mapping: lowercase extension (without dot) → list of accepted prefixes.
# A file must start with at least one of its prefixes.
_MAGIC: dict[str, list[bytes]] = {
    "pdf":  [b"%PDF"],
    "docx": [b"PK\x03\x04", b"PK\x05\x06", b"PK\x07\x08"],  # ZIP-based
    "pptx": [b"PK\x03\x04", b"PK\x05\x06", b"PK\x07\x08"],  # ZIP-based
    "txt":  [],   # no magic bytes for plain text
    "md":   [],   # no magic bytes for markdown
}

_ALLOWED_EXTENSIONS: frozenset[str] = frozenset(_MAGIC.keys())

# How many bytes we need to read for magic-byte checks (longest prefix + 1)
_MAGIC_CHECK_BYTES = 8


# ---------------------------------------------------------------------------
# Public helpers
# ---------------------------------------------------------------------------

def validate_upload(file_bytes: bytes, filename: str) -> None:
    """
    Validate an uploaded file before it is stored (§6.3 step 1).

    Checks performed (in order):
    1. Extension is in the allowed set.
    2. File size does not exceed ``config.MAX_UPLOAD_BYTES`` (20 MB).
    3. Magic bytes match the claimed extension (where applicable).

    Parameters
    ----------
    file_bytes:
        Raw bytes of the uploaded file.
    filename:
        Original filename supplied by the user (used only to read the
        extension; never used as a storage path).

    Raises
    ------
    ValueError
        With a descriptive message if any check fails.
    """
    # 1. Extension check
    suffix = pathlib.Path(filename).suffix.lstrip(".").lower()
    if not suffix:
        raise ValueError(
            f"File '{filename}' has no extension. "
            f"Allowed types: {', '.join(sorted(_ALLOWED_EXTENSIONS))}."
        )
    if suffix not in _ALLOWED_EXTENSIONS:
        raise ValueError(
            f"File type '.{suffix}' is not supported. "
            f"Allowed types: {', '.join(sorted(_ALLOWED_EXTENSIONS))}."
        )

    # 2. Size check
    size = len(file_bytes)
    if size == 0:
        raise ValueError("Uploaded file is empty.")
    if size > config.MAX_UPLOAD_BYTES:
        limit_mb = config.MAX_UPLOAD_BYTES // (1024 * 1024)
        actual_mb = size / (1024 * 1024)
        raise ValueError(
            f"File size {actual_mb:.1f} MB exceeds the {limit_mb} MB limit."
        )

    # 3. Magic-byte check (skip for extensions with no expected magic)
    required_prefixes = _MAGIC[suffix]
    if required_prefixes:
        header = file_bytes[:_MAGIC_CHECK_BYTES]
        if not any(header.startswith(prefix) for prefix in required_prefixes):
            raise ValueError(
                f"File '{filename}' does not appear to be a valid "
                f".{suffix.upper()} file (magic bytes mismatch)."
            )


def hash_file(file_bytes: bytes) -> str:
    """
    Return the SHA-256 hex digest of *file_bytes* (§6.3 step 2).

    Parameters
    ----------
    file_bytes:
        Raw bytes of the file.

    Returns
    -------
    str
        64-character lowercase hex string, e.g.
        ``"e3b0c44298fc1c149afbf4c8996fb92427ae41e4649b934ca495991b7852b855"``.
    """
    return hashlib.sha256(file_bytes).hexdigest()


def store_file(file_bytes: bytes, ext: str) -> pathlib.Path:
    """
    Write *file_bytes* to disk at a safe, UUID-based path (§6.3 step 3).

    The file is stored under::

        data/storage/resources/<year>/<uuid>.<ext>

    relative to the project root (``config.ROOT``).  The caller's
    original filename is **never** used as a path component.

    Parameters
    ----------
    file_bytes:
        Raw bytes to write.
    ext:
        Lowercase extension **without** the leading dot (e.g. ``"pdf"``).

    Returns
    -------
    pathlib.Path
        The path that was written, **relative to** ``config.ROOT``.
        Callers should store this relative path in the database so the
        project remains portable.

    Raises
    ------
    OSError
        If the directory cannot be created or the file cannot be written.
    """
    ext = ext.lstrip(".").lower()
    year = datetime.now(tz=timezone.utc).strftime("%Y")
    filename = f"{uuid.uuid4().hex}.{ext}"

    abs_dir = config.STORAGE_DIR / "resources" / year
    abs_dir.mkdir(parents=True, exist_ok=True)

    abs_path = abs_dir / filename
    abs_path.write_bytes(file_bytes)

    # Return path relative to project root for DB storage
    return abs_path.relative_to(config.ROOT)
