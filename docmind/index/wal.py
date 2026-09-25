"""
docmind/index/wal.py
--------------------
Append-only Write-Ahead Log for the CampusConnect inverted index (§12.6, §12.7).

The WAL guarantees that every indexing operation is recorded on disk
*before* any segment files are modified.  On restart, ``replay()`` lets
the indexer re-apply every operation that was not covered by the last
committed manifest.

File layout
-----------
``<index_dir>/wal.log``
    One JSON object per line, appended and fsynced after each write::

        {"seq": 1, "job_id": 41, "op": "add",    "doc_id": "R-045", "spool": "spool/41.json"}
        {"seq": 2, "job_id": 42, "op": "delete",  "doc_id": "M-023", "spool": "spool/42.json"}

    ``seq`` is a monotonically increasing integer; the indexer passes in
    the next value and ``append()`` returns it so the caller can track the
    current sequence number.

Public API
----------
WAL(index_dir)
    .append(entry: dict) -> int
        Append one entry to wal.log (fsync included).
        ``entry`` must contain a ``"seq"`` key.
        Returns the seq number that was written.
    .replay(after_seq: int) -> Iterator[dict]
        Yield every entry whose ``seq > after_seq``, in file order.
        Skips blank lines; logs and skips malformed JSON lines.
    .rotate(up_to_seq: int) -> None
        Drop all entries with ``seq <= up_to_seq`` by rewriting the file
        atomically.  Keeps the WAL from growing without bound after a
        successful flush.
    .path -> pathlib.Path
        Absolute path to wal.log (useful for tests).
"""

from __future__ import annotations

import json
import logging
import os
import pathlib
from typing import Iterator

log = logging.getLogger(__name__)

_WAL_FILENAME = "wal.log"


class WAL:
    """
    Append-only write-ahead log stored in *index_dir*/wal.log.

    Parameters
    ----------
    index_dir:
        Directory that contains (or will contain) ``wal.log``.
        Created automatically by :meth:`append` if it does not exist.
    """

    def __init__(self, index_dir: "pathlib.Path | str") -> None:
        self._dir = pathlib.Path(index_dir)

    # ------------------------------------------------------------------
    # Public: path
    # ------------------------------------------------------------------

    @property
    def path(self) -> pathlib.Path:
        """Absolute path to wal.log."""
        return self._dir / _WAL_FILENAME

    # ------------------------------------------------------------------
    # Public: append
    # ------------------------------------------------------------------

    def append(self, entry: dict) -> int:
        """
        Append *entry* to wal.log and fsync the file.

        Parameters
        ----------
        entry:
            A dict that **must** contain a ``"seq"`` key (int).  Any
            additional keys are stored verbatim.

        Returns
        -------
        int
            The ``seq`` value that was written.

        Raises
        ------
        KeyError
            If ``entry`` does not contain a ``"seq"`` key.
        OSError
            If the file cannot be opened or fsynced.
        """
        seq = entry["seq"]   # KeyError is intentional — caller must set seq
        self._dir.mkdir(parents=True, exist_ok=True)
        line = json.dumps(entry, ensure_ascii=False) + "\n"
        with self.path.open("a", encoding="utf-8") as fh:
            fh.write(line)
            fh.flush()
            os.fsync(fh.fileno())
        return seq

    # ------------------------------------------------------------------
    # Public: replay
    # ------------------------------------------------------------------

    def replay(self, after_seq: int = 0) -> Iterator[dict]:
        """
        Yield every WAL entry whose ``seq > after_seq``, in file order.

        Missing file → yields nothing (cold start).
        Blank lines are skipped silently.
        Malformed JSON lines are logged as warnings and skipped.

        Parameters
        ----------
        after_seq:
            Only entries strictly *after* this sequence number are yielded.
            Pass ``manifest["last_wal_seq"]`` here so already-committed
            entries are not replayed.
        """
        if not self.path.exists():
            return

        with self.path.open(encoding="utf-8", errors="replace") as fh:
            for lineno, raw in enumerate(fh, start=1):
                line = raw.strip()
                if not line:
                    continue
                try:
                    entry = json.loads(line)
                except json.JSONDecodeError:
                    log.warning(
                        "WAL %s line %d: malformed JSON, skipping: %r",
                        self.path, lineno, line[:80],
                    )
                    continue
                if entry.get("seq", 0) > after_seq:
                    yield entry

    # ------------------------------------------------------------------
    # Public: rotate
    # ------------------------------------------------------------------

    def rotate(self, up_to_seq: int) -> None:
        """
        Remove all entries with ``seq <= up_to_seq`` by rewriting wal.log
        atomically (write to wal.log.tmp, then os.replace).

        Called after a successful manifest commit so the WAL does not grow
        indefinitely.

        Parameters
        ----------
        up_to_seq:
            Entries at or below this sequence number are discarded.
        """
        if not self.path.exists():
            return

        keep: list[str] = []
        with self.path.open(encoding="utf-8", errors="replace") as fh:
            for raw in fh:
                stripped = raw.strip()
                if not stripped:
                    continue
                try:
                    entry = json.loads(stripped)
                    if entry.get("seq", 0) > up_to_seq:
                        keep.append(stripped)
                except json.JSONDecodeError:
                    pass   # drop malformed lines during rotation

        tmp = self.path.with_suffix(".log.tmp")
        content = "\n".join(keep) + ("\n" if keep else "")
        tmp.write_text(content, encoding="utf-8")
        os.replace(str(tmp), str(self.path))
