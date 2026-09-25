"""
datavault/baselines/sqlite_like.py
------------------------------------
Benchmark method B (§12.10): SQLite LIKE '%term%' baseline.

Loads the entire synthetic corpus into an in-memory SQLite table and executes
a LIKE-based query for each search term.  Multi-term queries use AND-chained
LIKE predicates.

This baseline is meant to represent "naïve database full-text search" —
faster than Python full-scan (C-level LIKE implementation) but still O(n)
per query and with no scoring.

Public API
----------
SqliteLikeSearcher(corpus)
    corpus : list of dicts from synthetic_corpus.generate().

    .search(query_string) -> set[str]
        Return the set of doc_ids that match ALL terms in the query via
        ``raw_text LIKE '%term%'`` (case-insensitive through SQLite's
        default NOCASE behaviour on ASCII text).

    .close()
        Close the in-memory SQLite connection.  The searcher can also be
        used as a context manager.
"""

from __future__ import annotations

import sqlite3
from typing import Any


class SqliteLikeSearcher:
    """
    Method B: load corpus into an in-memory SQLite table; query with LIKE.

    Construction creates the table, enables WAL journal mode (avoids locking
    overhead), and bulk-inserts all documents in a single transaction.

    Parameters
    ----------
    corpus : list[dict]
        Documents from synthetic_corpus.generate().
        Each document needs "doc_id" (str) and "raw_text" (str).
    """

    def __init__(self, corpus: list[dict[str, Any]]) -> None:
        self._conn = sqlite3.connect(":memory:")
        self._conn.execute("PRAGMA journal_mode = WAL")
        self._conn.execute(
            "CREATE TABLE docs (doc_id TEXT PRIMARY KEY, raw_text TEXT NOT NULL)"
        )
        self._conn.executemany(
            "INSERT INTO docs (doc_id, raw_text) VALUES (?, ?)",
            ((doc["doc_id"], doc["raw_text"]) for doc in corpus),
        )
        self._conn.commit()

    # ------------------------------------------------------------------
    # Public: search
    # ------------------------------------------------------------------

    def search(self, query: str) -> set[str]:
        """
        Return doc_ids matching all terms via LIKE '%term%'.

        Multi-term queries build ``raw_text LIKE ? AND raw_text LIKE ?``
        chains, which SQLite evaluates with short-circuit evaluation.

        Parameters
        ----------
        query : space-separated query string.

        Returns
        -------
        set[str] — matching doc_ids (empty set if no match or absent term).
        """
        terms = query.lower().split()
        if not terms:
            return set()

        # Build: WHERE raw_text LIKE ? AND raw_text LIKE ? …
        # SQLite LIKE is case-insensitive for ASCII by default.
        conditions = " AND ".join("lower(raw_text) LIKE ?" for _ in terms)
        params = tuple(f"%{t}%" for t in terms)
        sql = f"SELECT doc_id FROM docs WHERE {conditions}"

        cur = self._conn.execute(sql, params)
        return {row[0] for row in cur.fetchall()}

    # ------------------------------------------------------------------
    # Context-manager / cleanup
    # ------------------------------------------------------------------

    def close(self) -> None:
        """Close the in-memory database connection."""
        if self._conn:
            self._conn.close()
            self._conn = None

    def __enter__(self):
        return self

    def __exit__(self, *_):
        self.close()
