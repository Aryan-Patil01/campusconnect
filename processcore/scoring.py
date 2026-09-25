"""
processcore/scoring.py
-----------------------
BM25F-lite scoring formula (§12.5).

Formula
-------
    weighted_tf(t, d)  = 3·tf_title + 2·tf_tags + 1·tf_body
    norm(d)            = (1 − b) + b · len(d) / avgdl(category)
    saturation(t, d)   = weighted_tf · (k1 + 1) / (weighted_tf + k1 · norm(d))
    IDF_cat(t)         = ln( 1 + (N_cat − df_cat(t) + 0.5) / (df_cat(t) + 0.5) )
    score(d, q)        = status_factor(d) · Σ_t  IDF_cat(t) · saturation(t, d)

Parameters: k1 = 1.2, b = 0.75 (§12.5)

Field weights: title × 3, tags × 2, body × 1 (§12.2 field-mapping table)

Status factor (§12.5):
    open / active document  → 1.0
    closed team post        → 0.5
    anything else           → 1.0

Per-category statistics (N_cat, avgdl_cat, df_cat) are computed over the
*whole* live collection, **before** any filters are applied, so filtering
never changes scores (§12.5 note).

Public API
----------
score_document(doc_id, length, state, tf, terms, stats, df) -> float
    Score one document against a query.

rank_candidates(candidates, terms, stats, df, top_k) -> dict
    Score and sort a list of candidate dicts; return top-K per category.
    This is the function called by ranking_service.py.

idf(N, df_t) -> float
    Compute IDF for one term in one category.  Exposed for testing.

weighted_tf(tf_title, tf_tags, tf_body) -> int
    Compute the field-weighted TF.  Exposed for testing.

norm(length, avgdl, b=B) -> float
    Compute the length-normalisation factor.  Exposed for testing.
"""

import math
from typing import Optional

# ---------------------------------------------------------------------------
# BM25F-lite parameters (§12.5)
# ---------------------------------------------------------------------------
K1: float = 1.2
B:  float = 0.75


# ---------------------------------------------------------------------------
# Component functions (each exposed so tests can pin them to spec values)
# ---------------------------------------------------------------------------

def idf(N: int, df_t: int) -> float:
    """
    IDF_cat(t) = ln( 1 + (N_cat − df_cat(t) + 0.5) / (df_cat(t) + 0.5) )

    Parameters
    ----------
    N    : total number of live documents in the category
    df_t : number of documents in the category that contain the term

    Returns 0.0 when df_t <= 0 or N <= 0 (avoids log of ≤ 0).
    """
    if N <= 0 or df_t <= 0:
        return 0.0
    return math.log(1.0 + (N - df_t + 0.5) / (df_t + 0.5))


def weighted_tf(tf_title: int, tf_tags: int, tf_body: int) -> int:
    """
    weighted_tf = 3·tf_title + 2·tf_tags + 1·tf_body  (§12.5)
    """
    return 3 * tf_title + 2 * tf_tags + tf_body


def norm(length: int, avgdl: float, b: float = B) -> float:
    """
    norm(d) = (1 − b) + b · len(d) / avgdl(category)

    Returns 1.0 when avgdl is 0 (degenerate corpus — no length penalty).
    """
    if avgdl <= 0:
        return 1.0
    return (1.0 - b) + b * (length / avgdl)


def saturation(wtf: float, norm_d: float, k1: float = K1) -> float:
    """
    saturation(t, d) = weighted_tf · (k1 + 1) / (weighted_tf + k1 · norm(d))

    wtf    : weighted_tf(t, d)
    norm_d : norm(d)
    """
    if wtf <= 0:
        return 0.0
    return wtf * (k1 + 1.0) / (wtf + k1 * norm_d)


def status_factor(state: Optional[str]) -> float:
    """
    status_factor (§12.5):
        "closed" → 0.5   (closed team post, P-033 in the worked example)
        anything else → 1.0
    """
    if state and str(state).lower() == "closed":
        return 0.5
    return 1.0


# ---------------------------------------------------------------------------
# Document scorer
# ---------------------------------------------------------------------------

def score_document(
    doc_id: str,
    length: int,
    state: Optional[str],
    tf: dict,
    terms: list[str],
    stats: dict,
    df: dict,
) -> float:
    """
    Score one document against a set of query terms using BM25F-lite (§12.5).

    Parameters
    ----------
    doc_id  : e.g. "R-012" — category is derived from the first character
    length  : total token count (stored as "len" in docs.jsonl)
    state   : "open", "active", "closed", "sold", etc. — used for status_factor
    tf      : {term: [tf_title, tf_tags, tf_body]}  (§17.4b candidate format)
    terms   : query terms to score against (subset of tf.keys() is typical)
    stats   : {cat: {"N": int, "avgdl": float}}
    df      : {cat: {term: int}}  — document frequency per category

    Returns
    -------
    float — final BM25F-lite score (≥ 0.0)
    """
    cat = doc_id[0].upper()

    cat_stats = stats.get(cat, {})
    N     = int(cat_stats.get("N",     0))
    avgdl = float(cat_stats.get("avgdl", 0.0))

    cat_df = df.get(cat, {})

    norm_d = norm(length, avgdl)
    sf     = status_factor(state)

    total = 0.0
    for term in terms:
        if term not in tf:
            continue
        tf_vals  = tf[term]
        tf_t     = int(tf_vals[0]) if len(tf_vals) > 0 else 0
        tf_g     = int(tf_vals[1]) if len(tf_vals) > 1 else 0
        tf_b     = int(tf_vals[2]) if len(tf_vals) > 2 else 0
        wtf      = weighted_tf(tf_t, tf_g, tf_b)
        df_t     = int(cat_df.get(term, 0))
        idf_val  = idf(N, df_t)
        sat      = saturation(wtf, norm_d)
        total   += idf_val * sat

    return total * sf


# ---------------------------------------------------------------------------
# Batch ranker — called by ranking_service.py
# ---------------------------------------------------------------------------

def rank_candidates(
    candidates: list[dict],
    terms: list[str],
    stats: dict,
    df: dict,
    top_k: int = 5,
) -> dict:
    """
    Score every candidate and return the top-K per category.

    Parameters
    ----------
    candidates : list of dicts, each matching §17.4b format:
                   {"doc_id": "R-012", "len": 520, "state": "open",
                    "tf": {"esp32": [1, 1, 14]}}
    terms      : tokenised query terms
    stats      : {cat: {"N": int, "avgdl": float}}  — from search_service
    df         : {cat: {term: int}}                   — pre-filter doc freqs
    top_k      : maximum items per category in the reply

    Returns
    -------
    {
        "R": {"total": <int>, "items": [{"doc_id": ..., "score": ...}, ...]},
        "M": {...},
        "P": {...},
        "E": {...},
    }
    All four category keys are always present.
    """
    # Score every candidate
    scored: dict[str, list[tuple[float, str]]] = {}   # cat → [(score, doc_id)]

    for cand in candidates:
        doc_id = cand.get("doc_id", "")
        if not doc_id:
            continue
        cat    = doc_id[0].upper()
        length = int(cand.get("len", 0))
        state  = cand.get("state", "open")
        tf     = cand.get("tf", {})

        s = score_document(doc_id, length, state, tf, terms, stats, df)

        if cat not in scored:
            scored[cat] = []
        scored[cat].append((s, doc_id))

    # Build reply: sort by score desc, take top_k, fill missing cats
    result: dict[str, dict] = {}
    for cat in ("R", "M", "P", "E"):
        entries = scored.get(cat, [])
        total   = len(entries)
        entries.sort(key=lambda x: x[0], reverse=True)
        items   = [{"doc_id": doc_id, "score": round(score, 6)}
                   for score, doc_id in entries[:top_k]]
        result[cat] = {"total": total, "items": items}

    return result
