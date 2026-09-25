"""
datavault/baselines/full_scan.py
---------------------------------
Benchmark method A (§12.10): Python full-scan baseline.

For each query, iterate every document's raw_text in memory and check whether
ALL query terms appear as **exact tokens** in the document.  Tokenization
matches the docmind.tokenizer pipeline so that methods A and C return the same
document sets (the §12.10 sanity-check requirement).

"Exact token" means the term appears as a discrete token after applying the
same 7-step normalization used at index time (NFKC → lower → join rule →
alias map → split → stop-word drop → light stem).  This is intentionally
different from a substring LIKE match (that is method B); A is the *correct*
but slow reference implementation.

Why not just use substring matching?
  A raw ``"python" in text`` check would match "micropython", "cpython" etc.
  and would produce different result sets than the inverted index, breaking the
  correctness sanity check.  Token-level matching is the right semantic for
  "does this document contain the query term?".

Public API
----------
FullScanSearcher(corpus)
    corpus : list of dicts produced by synthetic_corpus.generate()
             Each dict must have a "raw_text" key and a "doc_id" key.

    .search(query_string) -> set[str]
        Return the set of doc_ids whose tokenized raw_text contains ALL
        tokenized query terms.  Empty set for absent-term queries.
"""

from __future__ import annotations

from typing import Any

from docmind.tokenizer import tokenize


class FullScanSearcher:
    """
    Method A: iterate every document and check for token-level matches.

    Construction is O(n · |doc|) — pre-tokenizes every document so that
    repeated search() calls pay only the set-membership cost, not
    re-tokenization.

    Parameters
    ----------
    corpus : list[dict]
        Documents from synthetic_corpus.generate().  Each document needs
        at least "doc_id" (str) and "raw_text" (str).
    """

    def __init__(self, corpus: list[dict[str, Any]]) -> None:
        # Pre-tokenize every document and store as a frozenset for O(1) lookup.
        self._docs: list[tuple[str, frozenset[str]]] = [
            (doc["doc_id"], frozenset(tokenize(doc["raw_text"])))
            for doc in corpus
        ]

    def search(self, query: str) -> set[str]:
        """
        Return the set of doc_ids whose token set contains ALL query terms.

        The query is tokenized with the same pipeline as the index so that
        results are identical to method C (the §12.10 correctness requirement).

        Parameters
        ----------
        query : space-separated query string, e.g. "esp32 sensor"

        Returns
        -------
        set[str] — doc_ids of matching documents (empty set if no match).
        """
        terms = frozenset(tokenize(query))
        if not terms:
            return set()

        matched: set[str] = set()
        for doc_id, token_set in self._docs:
            if terms <= token_set:   # all query terms present
                matched.add(doc_id)
        return matched
