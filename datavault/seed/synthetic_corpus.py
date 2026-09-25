"""
datavault/seed/synthetic_corpus.py
-----------------------------------
Synthetic corpus generator for the §12.10 benchmark.

Generates a Zipf-distributed corpus of *n* documents, each represented as a
plain-text string stored in a list (in-memory).  The same fixed seed produces
the same corpus every run so benchmarks are reproducible.

Design
------
Vocabulary
  * A large background vocabulary of 10 000 synthetic tokens
    ("word0000" … "word9999") drawn with Zipf-distributed frequency weights.
  * 20 seeded *technical* terms injected at controlled document frequencies:
      - "common" tier (df ≈ 15 % of corpus): esp32, arduino, python, linux
      - "medium" tier (df ≈  5 % of corpus): rtos, mqtt, i2c, gpio, sensor
      - "rare"   tier (df ≈  1 % of corpus): wroom32, lora, zephyr, micropython,
                                              hackathon, devkit, oscilloscope
      - "absent" term never inserted: "xyzzy"   (used as the absent query)
  * Zipf exponent α = 1.07  (≈ natural-language text frequency distribution)

Document structure
  Each document is a dict with four fields (matching the §12.2 field mapping):
      title       : short phrase (5-10 tokens)
      tags        : space-separated tokens (3-6 tokens)
      description : body text (50-150 tokens)
      category    : one of "R", "M", "P", "E" (round-robin)

  The "raw text" used by baseline A is ``title + " " + tags + " " + description``.

Public API
----------
generate(n, seed=42) -> list[dict]
    Return a list of *n* document dicts.  The result is deterministic for a
    given (n, seed) pair.

QUERIES : list[str]
    The fixed 50-query set used by the benchmark.  Queries span:
      - rare terms (single token, df ≈ 1 %)
      - common terms (single token, df ≈ 15 %)
      - two-term queries (both present, both absent, one each)
      - absent terms (never in corpus)

Each query is a plain string (space-separated terms).
"""

from __future__ import annotations

import random
import math
from typing import Any

# ---------------------------------------------------------------------------
# Seeded technical vocabulary (§12.10 "seeded technical terms")
# ---------------------------------------------------------------------------

# Frequency tiers: each tuple is (term, target_df_fraction).
# df_fraction is the *probability* that any given document contains the term.
_TECH_TERMS: list[tuple[str, float]] = [
    # common  (~15 % of docs)
    ("esp32",       0.15),
    ("arduino",     0.14),
    ("python",      0.13),
    ("linux",       0.12),
    # medium  (~5 % of docs)
    ("rtos",        0.05),
    ("mqtt",        0.05),
    ("i2c",         0.05),
    ("gpio",        0.05),
    ("sensor",      0.05),
    # rare    (~1 % of docs)
    ("wroom32",     0.01),
    ("lora",        0.01),
    ("zephyr",      0.01),
    ("micropython", 0.01),
    ("hackathon",   0.01),
    ("devkit",      0.01),
    ("oscilloscope",0.01),
    ("workshop",    0.02),
    ("embedded",    0.03),
    ("iot",         0.04),
    ("microcontroller", 0.03),
]

# "xyzzy" is intentionally absent from every document (used as an absent query).
ABSENT_TERM = "xyzzy"

# ---------------------------------------------------------------------------
# Fixed 50-query set (§12.10 "50 fixed queries")
# ---------------------------------------------------------------------------

QUERIES: list[str] = [
    # ── Rare single-term queries (df ≈ 1 %) ──────────────────────────────
    "wroom32",
    "lora",
    "zephyr",
    "micropython",
    "hackathon",
    "devkit",
    "oscilloscope",
    # ── Common single-term queries (df ≈ 12–15 %) ────────────────────────
    "esp32",
    "arduino",
    "python",
    "linux",
    # ── Medium single-term queries (df ≈ 5 %) ────────────────────────────
    "rtos",
    "mqtt",
    "i2c",
    "gpio",
    "sensor",
    "iot",
    "embedded",
    "workshop",
    "microcontroller",
    # ── Two-term: both present ────────────────────────────────────────────
    "esp32 arduino",
    "esp32 python",
    "esp32 gpio",
    "esp32 sensor",
    "esp32 rtos",
    "esp32 mqtt",
    "arduino sensor",
    "python linux",
    "iot sensor",
    "gpio i2c",
    # ── Two-term: one present, one absent ────────────────────────────────
    f"esp32 {ABSENT_TERM}",
    f"arduino {ABSENT_TERM}",
    f"python {ABSENT_TERM}",
    f"sensor {ABSENT_TERM}",
    f"gpio {ABSENT_TERM}",
    # ── Two-term: both absent ────────────────────────────────────────────
    f"{ABSENT_TERM} {ABSENT_TERM}zz",
    f"{ABSENT_TERM} faketermzz",
    # ── Absent single-term queries ───────────────────────────────────────
    ABSENT_TERM,
    "faketermzz",
    "nosuchwordintheindex",
    "unreachabletoken",
    "qzxqzx",
    # ── Two-term: rare + common ───────────────────────────────────────────
    "wroom32 esp32",
    "lora mqtt",
    "zephyr rtos",
    "hackathon python",
    "micropython esp32",
    "devkit arduino",
    "oscilloscope gpio",
    "workshop iot",
]

# Pad or trim to exactly 50
assert len(QUERIES) == 50, f"Expected 50 queries, got {len(QUERIES)}"

# ---------------------------------------------------------------------------
# Zipf weight helpers
# ---------------------------------------------------------------------------

_VOCAB_SIZE = 10_000          # background vocabulary size
_ZIPF_ALPHA = 1.07            # exponent (closer to 1 → heavier tail)


def _zipf_weights(n: int, alpha: float) -> list[float]:
    """Return Zipf frequency weights for ranks 1..n (unnormalised)."""
    return [1.0 / (k ** alpha) for k in range(1, n + 1)]


def _make_vocab_pool(rng: random.Random) -> list[str]:
    """
    Build a shuffled list of 10 000 background tokens ("word0000"…"word9999").
    Shuffled so rank-1 is not always "word0000" — the mapping is fixed by seed.
    """
    tokens = [f"word{i:04d}" for i in range(_VOCAB_SIZE)]
    rng.shuffle(tokens)
    return tokens


# ---------------------------------------------------------------------------
# Document generator
# ---------------------------------------------------------------------------

_CATEGORIES = ["R", "M", "P", "E"]

_TITLE_LEN    = (5, 10)    # min/max tokens in title
_TAGS_LEN     = (3, 6)     # min/max tokens in tags
_BODY_LEN     = (50, 150)  # min/max tokens in description


def generate(n: int, seed: int = 42) -> list[dict[str, Any]]:
    """
    Generate *n* synthetic documents with a deterministic random seed.

    Parameters
    ----------
    n    : number of documents to generate (1 000, 5 000, 20 000, …)
    seed : random seed (default 42 for reproducibility)

    Returns
    -------
    list of dicts, each with keys:
        doc_id      : str  — e.g. "R-00001"
        category    : str  — "R" / "M" / "P" / "E"
        title       : str  — space-separated title tokens
        tags        : str  — space-separated tags tokens
        description : str  — body text
        raw_text    : str  — title + tags + description concatenated
    """
    rng   = random.Random(seed)
    vocab = _make_vocab_pool(rng)

    # Zipf weights for sampling background tokens
    weights = _zipf_weights(_VOCAB_SIZE, _ZIPF_ALPHA)

    def _sample_tokens(k_min: int, k_max: int) -> list[str]:
        """Draw k ∈ [k_min, k_max] background tokens with Zipf weighting."""
        k = rng.randint(k_min, k_max)
        return rng.choices(vocab, weights=weights, k=k)

    def _maybe_inject(doc_tokens: list[str]) -> list[str]:
        """
        Randomly inject technical terms into a token list according to their
        target df fractions.  Each term is added once if the Bernoulli trial
        fires.
        """
        extras: list[str] = []
        for term, prob in _TECH_TERMS:
            if rng.random() < prob:
                extras.append(term)
        if extras:
            # Scatter the extras at random positions
            for term in extras:
                pos = rng.randint(0, len(doc_tokens))
                doc_tokens.insert(pos, term)
        return doc_tokens

    docs: list[dict[str, Any]] = []

    for i in range(n):
        cat    = _CATEGORIES[i % len(_CATEGORIES)]
        doc_id = f"{cat}-{i+1:05d}"

        title_tokens = _maybe_inject(_sample_tokens(*_TITLE_LEN))
        tags_tokens  = _maybe_inject(_sample_tokens(*_TAGS_LEN))
        body_tokens  = _maybe_inject(_sample_tokens(*_BODY_LEN))

        title       = " ".join(title_tokens)
        tags        = " ".join(tags_tokens)
        description = " ".join(body_tokens)
        raw_text    = " ".join([title, tags, description])

        docs.append({
            "doc_id":      doc_id,
            "category":    cat,
            "title":       title,
            "tags":        tags,
            "description": description,
            "raw_text":    raw_text,
        })

    return docs


# ---------------------------------------------------------------------------
# CLI: python datavault/seed/synthetic_corpus.py <n> [seed]
# ---------------------------------------------------------------------------

if __name__ == "__main__":
    import sys
    n_docs = int(sys.argv[1]) if len(sys.argv) > 1 else 1000
    rng_seed = int(sys.argv[2]) if len(sys.argv) > 2 else 42
    corpus = generate(n_docs, seed=rng_seed)
    print(f"Generated {len(corpus)} documents (seed={rng_seed}).")
    print("First doc:", corpus[0]["doc_id"], "|", corpus[0]["title"][:60])
    # Spot-check: count docs containing "esp32"
    esp32_count = sum(1 for d in corpus if "esp32" in d["raw_text"])
    print(f"  esp32 df: {esp32_count}/{n_docs} ({100*esp32_count/n_docs:.1f}%)")
    wroom_count = sum(1 for d in corpus if "wroom32" in d["raw_text"])
    print(f"  wroom32 df: {wroom_count}/{n_docs} ({100*wroom_count/n_docs:.1f}%)")
    absent_count = sum(1 for d in corpus if ABSENT_TERM in d["raw_text"])
    print(f"  '{ABSENT_TERM}' df: {absent_count}/{n_docs} (should be 0)")
