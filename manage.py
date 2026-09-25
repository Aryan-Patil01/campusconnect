"""
manage.py
---------
Command-line management script for CampusConnect.

Usage
-----
    python manage.py init-db                    # create tables from datavault/schema.sql
    python manage.py create-admin               # interactively create the one admin account
    python manage.py benchmark                  # run §12.10 benchmark (1k/5k/20k docs)
    python manage.py benchmark --sizes 1000     # single size
    python manage.py benchmark --quick          # 1k docs only, 2 reps (dev smoke-test)

The script uses only the standard library (sqlite3, pathlib, getpass, sys)
plus bcrypt for password hashing, as required by the design document (§9.1,
§14.3).
"""

import csv
import getpass
import pathlib
import statistics
import sys
import tempfile
import time

# ---------------------------------------------------------------------------
# Resolve paths
# ---------------------------------------------------------------------------
ROOT = pathlib.Path(__file__).resolve().parent
SCHEMA_PATH = ROOT / "datavault" / "schema.sql"


def _get_db():
    """Import get_connection lazily so the import error is clear."""
    from datavault.db import get_connection  # noqa: PLC0415
    return get_connection


# ---------------------------------------------------------------------------
# Command: init-db
# ---------------------------------------------------------------------------

def cmd_init_db():
    """
    Run datavault/schema.sql against data/campus.db.

    Safe to run on an existing database: all CREATE TABLE statements in the
    schema use IF NOT EXISTS semantics ... actually the design-doc DDL does not
    include IF NOT EXISTS, so we guard by checking whether the 'colleges'
    table already exists.  If the DB is non-empty we abort with a clear
    message so that accidental re-runs can't corrupt a live database.
    """
    if not SCHEMA_PATH.exists():
        sys.exit(f"ERROR: schema file not found at {SCHEMA_PATH}")

    get_connection = _get_db()

    with get_connection() as conn:
        # Check whether tables already exist.
        row = conn.execute(
            "SELECT name FROM sqlite_master WHERE type='table' AND name='colleges'"
        ).fetchone()
        if row is not None:
            sys.exit(
                "ERROR: database already initialised (table 'colleges' exists).\n"
                "Delete data/campus.db and re-run if you want a fresh database."
            )

        sql = SCHEMA_PATH.read_text(encoding="utf-8")

        # sqlite3.executescript() commits any open transaction first and then
        # runs the script outside our context-manager transaction, which is
        # fine here because DDL is not transactional in SQLite anyway.
        conn.executescript(sql)

    print(f"OK: database initialised at {_db_path()}")


# ---------------------------------------------------------------------------
# Command: create-admin
# ---------------------------------------------------------------------------

def cmd_create_admin():
    """
    Interactively create the single admin account described in §9.1.

    Prompts for an email address and a password (hidden input), hashes the
    password with bcrypt, and inserts a row into the 'users' table with
    role='admin'.  A college_id is not required for the admin account.
    """
    try:
        import bcrypt  # noqa: PLC0415
    except ModuleNotFoundError:
        sys.exit(
            "ERROR: bcrypt is not installed.\n"
            "Run: pip install bcrypt"
        )

    get_connection = _get_db()

    print("=== Create admin account ===")

    # --- email ---
    email = input("Admin email: ").strip()
    if not email:
        sys.exit("ERROR: email cannot be empty.")

    # --- name (display name, required by the schema NOT NULL constraint) ---
    name = input("Admin display name [Admin]: ").strip() or "Admin"

    # --- password ---
    while True:
        password = getpass.getpass("Password: ")
        if len(password) < 8:
            print("Password must be at least 8 characters. Try again.")
            continue
        confirm = getpass.getpass("Confirm password: ")
        if password != confirm:
            print("Passwords do not match. Try again.")
            continue
        break

    # Hash with bcrypt (work factor 12 is a sensible default).
    password_hash = bcrypt.hashpw(password.encode(), bcrypt.gensalt(rounds=12)).decode()

    with get_connection() as conn:
        # Guard against duplicate email (the schema has a UNIQUE constraint,
        # but a friendly message is better than a raw IntegrityError).
        existing = conn.execute(
            "SELECT id FROM users WHERE email = ?", (email,)
        ).fetchone()
        if existing is not None:
            sys.exit(f"ERROR: a user with email '{email}' already exists.")

        conn.execute(
            """
            INSERT INTO users (name, email, password_hash, role)
            VALUES (?, ?, ?, 'admin')
            """,
            (name, email, password_hash),
        )

    print(f"OK: admin account created for '{email}'.")


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

def _db_path():
    try:
        from datavault.db import DB_PATH  # noqa: PLC0415
        return DB_PATH
    except ImportError:
        return "data/campus.db"


# ---------------------------------------------------------------------------
# Command: seed
# ---------------------------------------------------------------------------

def cmd_seed():
    """
    Populate data/campus.db with the full ~300-item dataset (§18.2):
      1. seed_v0: 3 colleges, 4 users, 30 content rows (base dataset).
      2. seed_v1: 2 extra users + ~270 more rows including all tricky cases.

    The database must already be initialised with init-db.
    Each script aborts cleanly if already applied (idempotent).
    """
    get_connection = _get_db()
    from datavault.seed.seed_v0 import run as seed_v0  # noqa: PLC0415
    from datavault.seed.seed_v1 import run as seed_v1  # noqa: PLC0415
    with get_connection() as conn:
        seed_v0(conn)
    with get_connection() as conn:
        seed_v1(conn)


# ---------------------------------------------------------------------------
# Command: benchmark (§12.10)
# ---------------------------------------------------------------------------

def cmd_benchmark():
    """
    Run the §12.10 benchmark: methods A (full scan), B (SQLite LIKE), and
    C (our inverted index) against the fixed 50-query set at each corpus size.

    Options (read from sys.argv after "benchmark"):
        --sizes 1000,5000,20000   comma-separated list of corpus sizes
        --quick                   shorthand for --sizes 1000 with 2 repetitions

    Output:
        results/benchmark.csv   -- raw numbers (mean/p50/p95 per method/size)
        results/benchmark.png   -- bar chart (requires matplotlib)

    Sanity check:
        Before any timing, methods A and C must return the SAME document set
        for every query on a 500-doc sample corpus.  The benchmark aborts if
        they disagree.
    """
    # -- Parse args --------------------------------------------------------
    args = sys.argv[2:]
    quick = "--quick" in args

    sizes_str = None
    for i, a in enumerate(args):
        if a == "--sizes" and i + 1 < len(args):
            sizes_str = args[i + 1]

    if quick:
        sizes = [1000]
        reps  = 2
        warmup = 1
    elif sizes_str:
        sizes = [int(s.strip()) for s in sizes_str.split(",")]
        reps   = 5
        warmup = 2
    else:
        sizes  = [1000, 5000, 20000]
        reps   = 5
        warmup = 2

    print(f"Benchmark: sizes={sizes}, reps={reps}, warmup={warmup}")

    # -- Imports (lazy -- benchmark is optional) ----------------------------
    try:
        from datavault.seed.synthetic_corpus import generate, QUERIES
        from datavault.baselines.full_scan import FullScanSearcher
        from datavault.baselines.sqlite_like import SqliteLikeSearcher
        from docmind.index.segment import SegmentWriter
        from docmind.tokenizer import tokenize
        from processcore.search_service import load_snapshot, handle_search
    except ImportError as exc:
        sys.exit(f"ERROR: benchmark requires project dependencies: {exc}")

    # -- Sanity check: A == C on a 500-doc corpus --------------------------
    print("\n-- Sanity check (A == C on 500-doc sample) --")
    _sanity_check(generate, QUERIES, FullScanSearcher, load_snapshot, handle_search, tokenize)
    print("   PASSED: methods A and C agree on all queries.\n")

    # -- Results directory -------------------------------------------------
    results_dir = ROOT / "results"
    results_dir.mkdir(exist_ok=True)
    csv_path = results_dir / "benchmark.csv"
    png_path = results_dir / "benchmark.png"

    all_rows: list[dict] = []

    for n in sizes:
        print(f"-- Corpus size: {n:,} documents --")
        corpus = generate(n, seed=42)

        # - Method A: full scan --------------------------------------------
        print(f"   [A] Building full-scan searcher...", end=" ", flush=True)
        t_build_a = time.perf_counter()
        searcher_a = FullScanSearcher(corpus)
        t_build_a = (time.perf_counter() - t_build_a) * 1000
        print(f"done ({t_build_a:.0f} ms)")

        rows_a = _run_method(
            "A_full_scan", n, QUERIES,
            lambda q: searcher_a.search(q),
            warmup=warmup, reps=reps,
        )
        all_rows.extend(rows_a)

        # - Method B: SQLite LIKE ------------------------------------------
        print(f"   [B] Building SQLite LIKE searcher...", end=" ", flush=True)
        t_build_b = time.perf_counter()
        searcher_b = SqliteLikeSearcher(corpus)
        t_build_b = (time.perf_counter() - t_build_b) * 1000
        print(f"done ({t_build_b:.0f} ms)")

        rows_b = _run_method(
            "B_sqlite_like", n, QUERIES,
            lambda q: searcher_b.search(q),
            warmup=warmup, reps=reps,
        )
        all_rows.extend(rows_b)
        searcher_b.close()

        # - Method C: our inverted index -----------------------------------
        print(f"   [C] Building inverted index...", end=" ", flush=True)
        snapshot, t_build_c = _build_index(corpus, tokenize, SegmentWriter, load_snapshot)
        print(f"done ({t_build_c:.0f} ms)")

        rows_c = _run_method(
            "C_inverted_index", n, QUERIES,
            lambda q: _index_search(snapshot, handle_search, q),
            warmup=warmup, reps=reps,
        )
        all_rows.extend(rows_c)
        snapshot.close()

        # Print summary table for this size
        _print_size_summary(n, rows_a, rows_b, rows_c)

    # -- Write CSV ---------------------------------------------------------
    _write_csv(csv_path, all_rows)
    print(f"\nResults written to {csv_path}")

    # -- Write PNG ---------------------------------------------------------
    try:
        _write_chart(png_path, all_rows, sizes)
        print(f"Chart written to {png_path}")
    except ImportError:
        print("(matplotlib not installed -- skipping chart; pip install matplotlib)")
    except Exception as exc:
        print(f"(chart failed: {exc})")


# ---------------------------------------------------------------------------
# Benchmark helpers
# ---------------------------------------------------------------------------

def _sanity_check(generate, QUERIES, FullScanSearcher, load_snapshot, handle_search, tokenize):
    """
    Verify A and C return the same document sets on a 500-doc sample.
    Aborts the process if any discrepancy is found.
    """
    corpus = generate(500, seed=42)
    searcher_a = FullScanSearcher(corpus)
    snapshot, _ = _build_index(corpus, tokenize,
                                _import_segment_writer(), load_snapshot)

    mismatches = []
    for q in QUERIES:
        set_a = searcher_a.search(q)
        set_c = _index_search(snapshot, handle_search, q)
        if set_a != set_c:
            mismatches.append((q, set_a, set_c))

    snapshot.close()

    if mismatches:
        print(f"\nSANITY CHECK FAILED: {len(mismatches)} query/queries disagree:")
        for q, sa, sc in mismatches[:5]:   # show at most 5
            only_a = sorted(sa - sc)[:3]
            only_c = sorted(sc - sa)[:3]
            print(f"  query={q!r:30s}  only_in_A={only_a}  only_in_C={only_c}")
        sys.exit("Aborting benchmark: A and C must return identical result sets.")


def _import_segment_writer():
    from docmind.index.segment import SegmentWriter
    return SegmentWriter


def _build_index(corpus, tokenize, SegmentWriter, load_snapshot):
    """
    Build an in-process inverted index from a corpus list.

    Returns (snapshot, build_time_ms).
    The index lives in a temporary directory that persists as long as the
    returned snapshot is alive (we keep the tmpdir path on the snapshot
    object so it can be cleaned up by the caller via snapshot.close()).
    """
    import shutil

    tmpdir = pathlib.Path(tempfile.mkdtemp(prefix="cc_bench_"))
    index_dir  = tmpdir / "index"
    seg_dir    = index_dir / "segments"
    seg_dir.mkdir(parents=True)

    t0 = time.perf_counter()

    # Write one segment per 500 docs (matches FLUSH_DOCS threshold)
    BATCH = 500
    segments_rel: list[str] = []
    version = 0

    for batch_start in range(0, len(corpus), BATCH):
        batch  = corpus[batch_start : batch_start + BATCH]
        version += 1
        seg_name = f"seg_{version:06d}"
        seg_path = seg_dir / seg_name
        writer   = SegmentWriter(seg_path)

        for doc in batch:
            title_tok = tokenize(doc["title"])
            tags_tok  = tokenize(doc["tags"])
            body_tok  = tokenize(doc["description"])
            cat       = doc["category"]
            facets    = {"college": "SIT", "sem": 3}
            writer.add_document(
                doc_id       = doc["doc_id"],
                title_tokens = title_tok,
                tags_tokens  = tags_tok,
                body_tokens  = body_tok,
                facets       = facets,
            )

        writer.flush()
        segments_rel.append(f"segments/{seg_name}")

    # Write MANIFEST.json
    import json, os
    manifest = {
        "version":      version,
        "segments":     segments_rel,
        "last_wal_seq": 0,
    }
    tmp_m = index_dir / "MANIFEST.tmp"
    tmp_m.write_text(json.dumps(manifest, indent=2), encoding="utf-8")
    with tmp_m.open("r+b") as f:
        f.flush(); os.fsync(f.fileno())
    os.replace(str(tmp_m), str(index_dir / "MANIFEST.json"))

    t_build_ms = (time.perf_counter() - t0) * 1000

    snapshot = load_snapshot(index_dir)
    # Attach tmpdir cleanup reference to snapshot for caller convenience
    snapshot._bench_tmpdir = tmpdir      # type: ignore[attr-defined]

    # Monkey-patch close() to also remove tmpdir
    _orig_close = snapshot.close
    def _close_and_cleanup():
        _orig_close()
        shutil.rmtree(str(tmpdir), ignore_errors=True)
    snapshot.close = _close_and_cleanup  # type: ignore[method-assign]

    return snapshot, t_build_ms


def _index_search(snapshot, handle_search, query: str) -> set[str]:
    """
    Run one query against the snapshot (no ranking process) and return the
    set of doc_ids that contain ALL query terms (all categories combined).

    handle_search returns candidates for ANY query term (for BM25 ranking).
    For the §12.10 sanity check we need ALL-terms semantics to match method A,
    so we re-filter candidates to keep only docs whose TF dict contains every
    tokenized query term.
    """
    from processcore.search_service import _gather_candidates
    from docmind.tokenizer import tokenize as _tok

    terms = _tok(query)
    if not terms:
        return set()

    # Gather candidates (any term present)
    candidates = _gather_candidates(snapshot, terms, {})

    # Keep only docs that contain ALL terms
    result: set[str] = set()
    for doc_id, info in candidates.items():
        if all(t in info["tf"] for t in terms):
            result.add(doc_id)
    return result


def _run_method(
    method_name: str,
    corpus_size: int,
    queries: list[str],
    search_fn,
    warmup: int,
    reps: int,
) -> list[dict]:
    """
    Time search_fn(q) over all queries with warm-up runs.

    Returns a list of per-query result rows with keys:
        method, corpus_size, query, mean_ms, p50_ms, p95_ms
    """
    # Warm-up (discard timings)
    for _ in range(warmup):
        for q in queries:
            search_fn(q)

    # Timed repetitions
    # latencies[q] = list of ms for each rep
    latencies: dict[str, list[float]] = {q: [] for q in queries}

    for _ in range(reps):
        for q in queries:
            t0 = time.perf_counter()
            search_fn(q)
            latencies[q].append((time.perf_counter() - t0) * 1000)

    rows = []
    for q in queries:
        lats = sorted(latencies[q])
        rows.append({
            "method":      method_name,
            "corpus_size": corpus_size,
            "query":       q,
            "mean_ms":     round(statistics.mean(lats), 4),
            "p50_ms":      round(_percentile(lats, 50), 4),
            "p95_ms":      round(_percentile(lats, 95), 4),
            "min_ms":      round(lats[0], 4),
            "max_ms":      round(lats[-1], 4),
        })

    # Print one-line summary for this method+size
    all_means = [r["mean_ms"] for r in rows]
    print(
        f"      mean={statistics.mean(all_means):.3f} ms  "
        f"p95={_percentile(sorted(all_means), 95):.3f} ms  "
        f"(over {len(queries)} queries x {reps} reps)"
    )
    return rows


def _percentile(sorted_data: list[float], p: int) -> float:
    """Return the p-th percentile of a sorted list."""
    if not sorted_data:
        return 0.0
    idx = (p / 100) * (len(sorted_data) - 1)
    lo  = int(idx)
    hi  = min(lo + 1, len(sorted_data) - 1)
    frac = idx - lo
    return sorted_data[lo] * (1 - frac) + sorted_data[hi] * frac


def _print_size_summary(n: int, rows_a, rows_b, rows_c):
    """Print a compact comparison table for one corpus size."""
    def _agg(rows):
        means = [r["mean_ms"] for r in rows]
        return statistics.mean(means), _percentile(sorted(means), 95)

    ma, pa = _agg(rows_a)
    mb, pb = _agg(rows_b)
    mc, pc = _agg(rows_c)

    # Speed-up of C over A and B
    su_a = ma / mc if mc > 0 else float("inf")
    su_b = mb / mc if mc > 0 else float("inf")

    print(f"\n   +------------------+----------+----------+")
    print(f"   | Method (n={n:>6,}) | mean(ms) |  p95(ms) |")
    print(f"   |------------------+----------+----------|")
    print(f"   | A full scan      | {ma:8.3f} | {pa:8.3f} |")
    print(f"   | B SQLite LIKE    | {mb:8.3f} | {pb:8.3f} |")
    print(f"   | C inverted index | {mc:8.3f} | {pc:8.3f} |")
    print(f"   +------------------+----------+----------+")
    print(f"   Speed-up C vs A: {su_a:.1f}x   C vs B: {su_b:.1f}x\n")


def _write_csv(csv_path: pathlib.Path, rows: list[dict]):
    """Write all per-query rows to a CSV file."""
    if not rows:
        return
    fieldnames = list(rows[0].keys())
    with csv_path.open("w", newline="", encoding="utf-8") as f:
        writer = csv.DictWriter(f, fieldnames=fieldnames)
        writer.writeheader()
        writer.writerows(rows)


def _write_chart(png_path: pathlib.Path, rows: list[dict], sizes: list[int]):
    """
    Write a grouped bar chart of mean query latency by method and corpus size.

    Requires matplotlib.  Called only when matplotlib is available.
    """
    import matplotlib
    matplotlib.use("Agg")   # headless -- no display required
    import matplotlib.pyplot as plt
    import numpy as np

    # Aggregate: mean-of-means per (method, size)
    from collections import defaultdict
    agg: dict[tuple, list] = defaultdict(list)
    for r in rows:
        agg[(r["method"], r["corpus_size"])].append(r["mean_ms"])

    method_labels = {
        "A_full_scan":       "A: Full scan",
        "B_sqlite_like":     "B: SQLite LIKE",
        "C_inverted_index":  "C: Inverted index",
    }
    methods = ["A_full_scan", "B_sqlite_like", "C_inverted_index"]
    colours = ["#e07b54", "#5b8db8", "#5aaa6f"]

    x      = np.arange(len(sizes))
    width  = 0.25
    fig, ax = plt.subplots(figsize=(10, 5))

    for i, (method, colour) in enumerate(zip(methods, colours)):
        means = []
        for sz in sizes:
            vals = agg.get((method, sz), [0.0])
            means.append(statistics.mean(vals) if vals else 0.0)
        bars = ax.bar(x + i * width, means, width, label=method_labels[method],
                      color=colour, alpha=0.88, edgecolor="white", linewidth=0.5)
        # Value labels on bars
        for bar, val in zip(bars, means):
            if val > 0:
                ax.text(
                    bar.get_x() + bar.get_width() / 2,
                    bar.get_height() * 1.02,
                    f"{val:.2f}",
                    ha="center", va="bottom", fontsize=7,
                )

    ax.set_xlabel("Corpus size (documents)", fontsize=11)
    ax.set_ylabel("Mean query latency (ms)", fontsize=11)
    ax.set_title("CampusConnect §12.10 Benchmark: A vs B vs C", fontsize=13, fontweight="bold")
    ax.set_xticks(x + width)
    ax.set_xticklabels([f"{sz:,}" for sz in sizes])
    ax.legend(fontsize=9)
    ax.set_yscale("log")           # log scale makes A/B/C visible together
    ax.yaxis.set_major_formatter(
        matplotlib.ticker.FuncFormatter(lambda v, _: f"{v:.3g}")
    )
    ax.grid(axis="y", linestyle="--", alpha=0.4)
    fig.tight_layout()
    fig.savefig(str(png_path), dpi=150, bbox_inches="tight")
    plt.close(fig)


# ---------------------------------------------------------------------------
# Entry point
# ---------------------------------------------------------------------------

COMMANDS = {
    "init-db":      cmd_init_db,
    "create-admin": cmd_create_admin,
    "seed":         cmd_seed,
    "benchmark":    cmd_benchmark,
}


def main():
    if len(sys.argv) < 2 or sys.argv[1] not in COMMANDS:
        names = ", ".join(COMMANDS)
        print(f"Usage: python manage.py [{names}]")
        sys.exit(1)
    COMMANDS[sys.argv[1]]()


if __name__ == "__main__":
    main()
