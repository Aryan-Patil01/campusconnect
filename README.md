# CampusConnect
> *One Search. Every Campus. Endless Connections.*

A multi-process search engine and student collaboration platform built with Python, FastAPI, SQLite, and a custom persistent inverted index (no Elasticsearch or SQLite FTS5).

---

## 1. Project Description

**CampusConnect** solves the problem of campus information fragmentation. Academic notes, lab manuals, student marketplace listings (electronics, components, books), project/hackathon team recruiting, and official college events typically live across disparate channels (WhatsApp groups, notice boards, social media, Google Drives).

CampusConnect unifies these into **one fast, local, grouped search interface** powered by an operating-system-level multi-process architecture and a custom inverted index engine.

### Key Features
- **Unified Campus Search**: Sub-millisecond grouped search results across Academic Resources (`R-`), Marketplace Items (`M-`), Projects & Teams (`P-`), and Campus Events (`E-`), plus non-blocking external web recommendations.
- **Custom Persistent Inverted Index**: Built from scratch using immutable segments, a write-ahead log (WAL), atomic manifest commits, delta segments, and BM25F-lite ranking with per-category statistics.
- **Academic Resource Hub**: Upload and download study resources (PDF, PPTX, DOCX) with text extraction, duplicate SHA-256 detection, and live background indexing status.
- **Student Marketplace**: Buy, sell, or exchange hardware, sensors, and textbooks with privacy-protected contact reveals and instant tombstone deletion on sale.
- **Project & Hackathon Team Finder**: Recruit teammates by specific role requirements with atomic slot locking (`BEGIN IMMEDIATE`) to prevent concurrent over-subscription.
- **Student & Admin Portals**: Session-based authentication, user account dashboard (managing uploads, listings, teams, incoming/outgoing join requests), and moderation/publishing tools for admins.

---

## 2. Architecture Summary

CampusConnect maps core Computer Science subjects directly to dedicated engines, detailed fully in the master specification: **[docs/design.md](docs/design.md)**.

### Engine Mapping

| Engine | CS Subject Area | Responsibilities | Key Technologies |
|---|---|---|---|
| **WebVerse** | Web Technology | FastAPI application, Jinja2 SSR templates, RESTful API endpoints, session management. | FastAPI, Starlette, Jinja2, Uvicorn |
| **DataVault** | Database Management (DBMS) | SQLite with WAL mode, relational schema (14 tables), transactions, seed datasets, benchmark baselines. | SQLite3, WAL mode |
| **ProcessCore** | Operating Systems | 7-process orchestration, supervisor liveness monitoring, IPC pipes & sockets, shared-memory heartbeats. | `multiprocessing`, IPC, shared memory |
| **DocMind / RankLogic** | DSA & Information Retrieval | Document text extraction, custom tokenizer & stemmer, inverted index writer/reader, segment merge, BM25F-lite ranker. | Python, `pypdf`, `python-docx`, `python-pptx` |
| **DevFlow** | Software Engineering | Automated test suite (unit, concurrency, integration, recovery), benchmarks, recovery verification, and project management CLI. | `pytest`, `manage.py` |

> **Presentation Note (`RankLogic` ↔ `DocMind`)**: Engine 2 is referred to as **RankLogic (DSA)** in the Gate 0/1 review slides and is implemented across `docmind/` (tokenization, text extraction, WAL, segments, recovery) and `processcore/scoring.py` / `processcore/ranking_service.py` (BM25F-lite scoring and ranking service).

### Multi-Process Pipeline

The runtime environment consists of 7 isolated OS processes coordinated by a supervisor:

```
                          ┌──────────────────────┐
                          │    P0: Supervisor    │
                          └──────────┬───────────┘
                                     │ monitors heartbeats & restarts
          ┌──────────────┬───────────┴───────────┬──────────────┐
          ▼              ▼                       ▼              ▼
   ┌─────────────┐ ┌─────────────┐        ┌─────────────┐ ┌─────────────┐
   │ P1: Web/API │ │ P2: Doc     │        │ P4: Search  │ │ P6: Web/API │
   │  (FastAPI)  │ │ Workers (×2)│        │   Service   │ │  External   │
   └──────┬──────┘ └──────┬──────┘        └──────┬──────┘ └─────────────┘
          │               │ spool                │ query
          │               ▼                      ▼
          │        ┌─────────────┐        ┌─────────────┐
          │        │ P3: Indexer │───────▶│ P5: Ranking │
          │        │ (WAL/Segs)  │ manifest (BM25F-lite)│
          │        └─────────────┘        └─────────────┘
          ▼
   ┌─────────────┐
   │ SQLite DB   │
   │ (DataVault) │
   └─────────────┘
```

1. **P0 (Supervisor)**: Launches child processes in dependency order, tracks liveness via a shared-memory heartbeat array, and restarts failed processes with exponential backoff.
2. **P1 (Web/API Server)**: Serves user-facing HTML templates and JSON API routes via Uvicorn/FastAPI.
3. **P2 (Document Extraction Workers ×2)**: Extract text asynchronously from uploaded PDFs, slide decks, and documents without blocking the web server.
4. **P3 (Single-Writer Indexer)**: Writes postings to disk segments with write-ahead logging (WAL), atomic manifest swap, and `/api/admin/commit` force-flush control.
5. **P4 (Search Service)**: Tokenizes incoming search queries, loads immutable segment snapshots, gathers candidate documents, and applies filters.
6. **P5 (Ranking Service)**: Scores candidates using BM25F-lite with per-category statistics and status decay factors.
7. **P6 (External Search)**: Fetches external YouTube/web recommendations asynchronously with a local cache and timeout fallback.

---

## 3. Prerequisites

- **Python 3.10+** (tested on Python 3.10, 3.11, 3.12)
- **Windows, macOS, or Linux** (platform-agnostic paths and Windows `spawn` multiprocessing support included)
- Standard development tools (`git`, `pip`)

---

## 4. Setup and Installation

Follow these steps in order to install and start CampusConnect:

### 1. Clone the repository and navigate to root:
```bash
git clone https://github.com/your-username/campusconnect.git
cd campusconnect
```

### 2. Create and activate a virtual environment:
```bash
# Windows
python -m venv venv
venv\Scripts\activate

# macOS / Linux
python3 -m venv venv
source venv/bin/activate
```

### 3. Install dependencies:
```bash
pip install -r requirements.txt
```

### 4. Initialize the database schema:
Creates the SQLite database at `data/campus.db` with all 14 tables:
```bash
python manage.py init-db
```

### 5. Create the admin account:
Interactively sets up the single system administrator account:
```bash
python manage.py create-admin
```
*(Enter admin email and a password of at least 8 characters)*

### 6. Seed the database:
Populates ~300 realistic campus records (colleges, users, study notes, components, teams, events):
```bash
python manage.py seed
```

### 7. Run the full platform:
Starts the supervisor process (P0) which initializes all engines, workers, search services, and the web server:
```bash
python run_all.py
```

Once started, open your browser at:
- **Search & Student Portal**: [http://localhost:8000/search](http://localhost:8000/search)
- **Student Dashboard**: [http://localhost:8000/dashboard](http://localhost:8000/dashboard)
- **Student Login / Register**: [http://localhost:8000/login](http://localhost:8000/login) | [http://localhost:8000/register](http://localhost:8000/register)
- **Admin Panel**: [http://localhost:8000/admin](http://localhost:8000/admin)
- **Interactive OpenAPI Docs**: [http://localhost:8000/docs](http://localhost:8000/docs)

*(Note: For isolated UI/API development without multiprocessing, you can run `uvicorn webverse.app:app --reload --port 8000`)*

---

## 5. Running Tests

The test suite covers unit tests, integration pipelines, concurrency transactions, crash recovery, and search quality:

```bash
# Run all tests
pytest

# Run tests in quiet mode with brief tracebacks
pytest tests/ -q --tb=short

# Run specific test suites
pytest tests/unit/
pytest tests/integration/
pytest tests/concurrency/
pytest tests/recovery/
pytest tests/quality/
```

All **410 tests** pass with zero failures.

---

## 6. Running Benchmarks

CampusConnect includes an automated benchmark comparing:
- **Method A**: Full scan (in-memory unindexed scan)
- **Method B**: SQLite `LIKE '%term%'`
- **Method C**: Custom persistent inverted index (ours)

```bash
# Quick benchmark (1,000 documents, 2 repetitions)
python manage.py benchmark --quick

# Full multi-size benchmark (1,000, 5,000, and 20,000 documents)
python manage.py benchmark

# Specific corpus size
python manage.py benchmark --sizes 1000,5000
```

Results are saved to:
- `results/benchmark.csv` (detailed latency numbers: min, p50, p95, mean)
- `results/benchmark.png` (comparison bar chart across corpus sizes)

---

## 7. Known Limitations

As documented in **[docs/design.md Section 21.2](docs/design.md#212-known-limitations-be-upfront-about-these)**, the following trade-offs were deliberately made:

| Limitation | Why we accept it |
|---|---|
| **Single machine, single index writer** | Sufficient for tens of thousands of campus documents; eliminates distributed consensus overhead and keeps crash recovery transparent. |
| **OR semantics for multi-term queries, no phrase search** | Phrase search requires storing exact term positions in postings, adding design complexity beyond the project timeline. Candidate filtering and BM25F ranking ensure high relevance. |
| **Light stemmer; `ESP 32` (with a space) is not merged** | Predictable, lightweight, and explainable without heavy NLP dependencies. Documented in Section 12.2. |
| **One total length used in BM25F ("BM25F-lite")** | Uses a unified document length per entry rather than tracking length per field separately; verified as an accurate simplification. |
| **SQLite allows one writer at a time** | Short transactions, WAL mode, and `busy_timeout` handle concurrent campus loads reliably without database locking issues. |
| **Scanned PDFs are found by metadata only** | OCR pipelines for scanned images are explicitly out of scope. |
| **Supervisor is a single point of failure** | Standard for single-node architectures; an external watchdog or OS system service can restart the supervisor if terminated. |

---

## 8. License & Academic Integrity

Developed as a college mini-project demonstrating Systems Engineering, Operating Systems, Database Management, and Web Technologies. Free to use for study and educational reference.
