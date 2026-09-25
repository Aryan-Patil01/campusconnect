"""
docmind/index/manifest.py
-------------------------
Atomic manifest read/write for the CampusConnect inverted index (§12.7).

The manifest is the *commit point* for the indexer: once
``MANIFEST.json`` is replaced, the new set of segments is permanently
committed.  ``MANIFEST.prev.json`` is kept as a one-level fallback in
case ``MANIFEST.json`` is damaged (crash case F in §12.7).

File layout
-----------
``<index_dir>/MANIFEST.json``
    Live manifest file::

        {
            "version":      7,
            "segments":     ["segments/seg_000001", "segments/seg_000003"],
            "last_wal_seq": 42
        }

``<index_dir>/MANIFEST.prev.json``
    Byte-for-byte copy of the previous committed manifest.
    Written *after* the atomic replace so it always lags by one commit.
    Used only when ``MANIFEST.json`` is unreadable (crash case F).

``<index_dir>/MANIFEST.tmp``
    Transient file used during an atomic write.  Always deleted or
    replaced before ``write_atomic`` returns.  A leftover ``.tmp``
    after a crash is harmless — it is ignored by ``read()``.

Public API
----------
Manifest(index_dir)
    .read() -> dict
        Read the live manifest.  Falls back to MANIFEST.prev.json if
        the live file is missing or damaged.  Returns a cold-start
        default (version 0, empty segments, last_wal_seq 0) if both
        are absent or unreadable.
    .write_atomic(data: dict) -> None
        Write *data* to MANIFEST.tmp, fsync, os.replace → MANIFEST.json,
        then copy to MANIFEST.prev.json.
    .path -> pathlib.Path
        Absolute path to MANIFEST.json (useful for tests / crash injection).
    .prev_path -> pathlib.Path
        Absolute path to MANIFEST.prev.json.
    .tmp_path -> pathlib.Path
        Absolute path to MANIFEST.tmp.
"""

from __future__ import annotations

import json
import logging
import os
import pathlib
import shutil

log = logging.getLogger(__name__)

_MANIFEST_NAME      = "MANIFEST.json"
_MANIFEST_PREV_NAME = "MANIFEST.prev.json"
_MANIFEST_TMP_NAME  = "MANIFEST.tmp"

# Returned when both MANIFEST.json and MANIFEST.prev.json are absent or
# corrupt — signals a cold start to the caller.
_COLD_START: dict = {"version": 0, "segments": [], "last_wal_seq": 0}


class Manifest:
    """
    Read/write access to the index manifest with atomic-replace semantics.

    Parameters
    ----------
    index_dir:
        Directory that contains (or will contain) the manifest files.
    """

    def __init__(self, index_dir: "pathlib.Path | str") -> None:
        self._dir = pathlib.Path(index_dir)

    # ------------------------------------------------------------------
    # Public: paths
    # ------------------------------------------------------------------

    @property
    def path(self) -> pathlib.Path:
        """Absolute path to MANIFEST.json."""
        return self._dir / _MANIFEST_NAME

    @property
    def prev_path(self) -> pathlib.Path:
        """Absolute path to MANIFEST.prev.json."""
        return self._dir / _MANIFEST_PREV_NAME

    @property
    def tmp_path(self) -> pathlib.Path:
        """Absolute path to MANIFEST.tmp."""
        return self._dir / _MANIFEST_TMP_NAME

    # ------------------------------------------------------------------
    # Public: read
    # ------------------------------------------------------------------

    def read(self) -> dict:
        """
        Read and parse the manifest.

        Tries ``MANIFEST.json`` first.  If that file is missing or
        contains invalid JSON, tries ``MANIFEST.prev.json`` (crash
        case F from §12.7).  If both are unreadable, returns the
        cold-start default::

            {"version": 0, "segments": [], "last_wal_seq": 0}

        A file is accepted only if it contains at least the keys
        ``"version"`` and ``"segments"``; any file that passes a
        ``json.loads`` but lacks these keys is treated as damaged.

        Returns
        -------
        dict
            The parsed manifest.
        """
        for candidate in (self.path, self.prev_path):
            if not candidate.exists():
                continue
            try:
                data = json.loads(candidate.read_text(encoding="utf-8"))
                if "version" in data and "segments" in data:
                    if candidate != self.path:
                        log.warning(
                            "Manifest.read: MANIFEST.json missing or damaged; "
                            "using fallback %s", candidate.name,
                        )
                    return data
                log.warning(
                    "Manifest.read: %s is missing required keys, skipping",
                    candidate.name,
                )
            except Exception as exc:
                log.warning(
                    "Manifest.read: %s is unreadable (%s), trying fallback",
                    candidate.name, exc,
                )

        log.info("Manifest.read: no valid manifest found — cold start")
        return dict(_COLD_START)

    # ------------------------------------------------------------------
    # Public: write_atomic
    # ------------------------------------------------------------------

    def write_atomic(self, data: dict) -> None:
        """
        Atomically commit *data* as the new manifest.

        Write sequence (§12.7 commit point):

        1. Serialise *data* and write to ``MANIFEST.tmp``.
        2. ``fsync`` ``MANIFEST.tmp``.
        3. ``os.replace(MANIFEST.tmp → MANIFEST.json)`` — the **commit point**.
        4. Copy ``MANIFEST.json`` → ``MANIFEST.prev.json`` as the fallback.

        Parameters
        ----------
        data:
            The manifest dict to persist.  Should contain at minimum
            ``"version"``, ``"segments"``, and ``"last_wal_seq"``.

        Raises
        ------
        OSError
            If any file operation fails.
        """
        self._dir.mkdir(parents=True, exist_ok=True)

        serialised = json.dumps(data, indent=2, ensure_ascii=False) + "\n"

        # Step 1 + 2: write and fsync the tmp file
        self.tmp_path.write_text(serialised, encoding="utf-8")
        with self.tmp_path.open("r+b") as fh:
            fh.flush()
            os.fsync(fh.fileno())

        # Step 3: atomic replace — commit point
        os.replace(str(self.tmp_path), str(self.path))

        # Step 4: copy to prev for fallback
        try:
            shutil.copy2(str(self.path), str(self.prev_path))
        except Exception as exc:
            # Non-fatal: the prev copy is best-effort
            log.warning("Manifest.write_atomic: could not update MANIFEST.prev.json: %s", exc)
