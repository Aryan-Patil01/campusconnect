# Stage S2 Portfolio Pack — Written Answers & HTML Evidence Links

**Team:** `5A-T04` (Team `04` / Gate 0 Ref: `A3`)  |  **Guide:** Miss Manasi Shahapurkar (`Manasi S`)  |  **Course:** `25ECSW301`
**GitHub Repo:** `https://github.com/Aryan-Patil01/campusconnect.git`

Use the exact sections below to paste into **Stage S2 (System Architecture Design)** (`S2.1` through `S2.7`) on your portfolio portal.

## S2.1 · Architecture Diagram
**HTML Evidence Page (GitHub):** `https://github.com/Aryan-Patil01/campusconnect/blob/main/docs/s2_html/S2.1_architecture_diagram.html`  
**Local HTML File:** `docs/s2_html/S2.1_architecture_diagram.html`

```text
CampusConnect is organized into four cooperating CSE engines running across seven supervised OS processes (P0–P6) to isolate HTTP serving, CPU-heavy parsing, persistent indexing, and external API calls:

• P0 Supervisor (processcore/supervisor.py): Boots P3 -> P4 -> P5 -> P2x2 -> P6 -> P1 in dependency order, monitors 1-second shared-memory heartbeats, dispatches index_jobs every 500 ms over private duplex Pipes, and auto-restarts crashed children with exponential backoff (max 5 restarts in 60s).
• E4 · WebVerse (P1 & P6): FastAPI + Uvicorn (port 8000) renders 16 Jinja2 SSR pages and 6 REST routers, while isolated P6 (:6102) queries YouTube Data API v3 behind a 2s timeout, 24h cache, and 3-strike circuit breaker.
• E3/E1 · Search & Indexing (P2, P3, P4, P5): P2 workers extract/tokenize PDF/DOCX/PPTX uploads; single-writer P3 appends WAL logs, writes immutable binary <IHHH> segments, and atomically swaps MANIFEST.json; P4 (:6100) serves lock-free snapshot candidate sets; P5 (:6101) applies category-isolated BM25F-lite scoring.
• E2 · DataVault: SQLite 3 in WAL mode (data/campus.db, 14 normalized 3NF tables) holds transactional truth and hydrates live prices, sold flags, and open team slots for P1 before display.
```

## S2.2 · Responsibilities and Interfaces
**HTML Evidence Page (GitHub):** `https://github.com/Aryan-Patil01/campusconnect/blob/main/docs/s2_html/S2.2_responsibilities_and_interfaces.html`  
**Local HTML File:** `docs/s2_html/S2.2_responsibilities_and_interfaces.html`

```text
Each engine maintains clean ownership and communicates strictly through frozen contracts (docs/api_contracts.md):

1. E1 DocMind / RankLogic (Vikas Betageri): Owns 7-step digit-guarded tokenizer (docmind/tokenizer.py), PDF/DOCX/PPTX/TXT extractors, binary segments (postings.bin <IHHH>, terms.jsonl, docs.jsonl), wal.log, MANIFEST.json, and BM25F scoring (processcore/scoring.py). Does NOT own SQL mutations or HTTP routing.
2. E2 DataVault (Laviza Maniyar): Owns 14-table SQLite WAL schema (datavault/schema.sql), foreign keys/CHECK invariants, SHA-256 blob deduplication, BEGIN IMMEDIATE last-slot team lock (teams.py), index_jobs ledger, and batch UI hydration (display.py).
3. E3 ProcessCore (Namrata Suryavanshi): Owns process supervision (supervisor.py), shared-memory heartbeats (heartbeat.py), private Pipe job routing, and UTF-8 JSON TCP Listener/Client channels (ipc.py, ports 6100–6102) guarded by a 32-byte SHA-256 authkey.
4. E4 WebVerse (Aryan Sunil Patil): Owns FastAPI app (webverse/app.py), 6 domain routers (auth, search, resources, listings, projects, admin), bcrypt + signed cookie RBAC, 20 MB magic-byte upload checks, and P6 external recommendations.

Key Interfaces: HTTP REST (/api/search, /api/web, /api/resources, /api/listings, /api/projects, /api/admin/*, /health), TCP/JSON IPC (:6100 Search, :6101 Rank, :6102 External), Private Duplex Pipes (P0 <-> P2), and DataVault Repository API.
```

## S2.3 · Engine Interactions and Dependencies
**HTML Evidence Page (GitHub):** `https://github.com/Aryan-Patil01/campusconnect/blob/main/docs/s2_html/S2.3_engine_interactions_and_dependencies.html`  
**Local HTML File:** `docs/s2_html/S2.3_engine_interactions_and_dependencies.html`

```text
1. Dependency Boot Order: P0 spawns P3 Indexer -> P4 Search -> P5 Ranker -> P2 Workers (x2) -> P6 External -> P1 WebVerse so listeners bind cleanly before client connections arrive.
2. Search & Hydration Interaction: Browser sends parallel /api/search and /api/web requests. P1 acquires _search_lock and calls P4 (:6100) -> P4 calls P5 (:6101) for BM25F scoring -> P1 hydrates live DataVault fields via display.get_many() -> JSON response renders grouped R/M/P/E cards while /api/web loads P6 (:6102) independently.
3. Upload-to-Index Interaction: P1 validates file size (<=20 MB) & magic bytes -> E2 inserts resource + 'pending' index_jobs row -> P0 dispatcher sends job over private Pipe to P2 worker -> P2 extracts text to JSON spool -> P3 appends WAL, writes binary segment, updates MANIFEST.json, and notifies P4 hot reload.
4. Failure Isolation: If P5 fails, P4 gracefully returns status='partial' unranked results; if P4 drops, P1 closes stale socket, retries once, or returns 503; if P6 hits 3 external errors/quotaExceeded, it trips a 300s circuit breaker and serves fallback YouTube links with 0 ms delay on campus search.
```

## S2.4 · Alternatives Considered and Decisions
**HTML Evidence Page (GitHub):** `https://github.com/Aryan-Patil01/campusconnect/blob/main/docs/s2_html/S2.4_alternatives_considered_and_decisions.html`  
**Local HTML File:** `docs/s2_html/S2.4_alternatives_considered_and_decisions.html`

```text
• Web Layer — Chosen: FastAPI + Uvicorn + Jinja2 SSR + Vanilla JS | Rejected: Django ORM, React SPA, Node/Express, Spring Boot. Reason: Keeps SQL/transactions visible for DBMS evaluation, provides automatic Swagger /docs, avoids JS bundler overhead, and prevents XSS via Jinja auto-escaping.
• Database — Chosen: SQLite 3 (WAL mode, busy_timeout=5000ms) + custom SQL repos | Rejected: PostgreSQL/MySQL servers, ORM abstractions. Reason: Zero external DB setup on lab PCs while showcasing explicit 3NF DDL, B-tree indexes, and BEGIN IMMEDIATE locking.
• Search Engine — Chosen: Custom binary inverted index (<IHHH>, WAL, BM25F) | Rejected: Elasticsearch, SQLite FTS5, SQL LIKE '%kw%'. Reason: Core DSA/IR requirement; full control over syllabus tokenization (esp-32, cs301) and benchmarked 2.2x faster than SQL LIKE at 20,000 docs (27.71 ms vs 59.97 ms).
• Concurrency — Chosen: OS multiprocessing (P0–P6) + private Pipes & TCP JSON IPC | Rejected: Python threading, shared multiprocessing.Queue. Reason: Bypasses Python GIL during CPU-heavy PDF/DOCX extraction and eliminates shared Queue feeder-lock deadlocks when a worker crashes mid-read.
```

## S2.5 · At Least Three Architecture Decisions (ADRs)
**HTML Evidence Page (GitHub):** `https://github.com/Aryan-Patil01/campusconnect/blob/main/docs/s2_html/S2.5_architecture_decisions_adrs.html`  
**Local HTML File:** `docs/s2_html/S2.5_architecture_decisions_adrs.html`

```text
ADR-001 (Data Model & Persistence Split): Store relational truth in SQLite WAL (14 tables) with explicit transaction repos (datavault/repos/), and store search structures in custom immutable disk segments (<IHHH>, terms.jsonl, docs.jsonl) mutated solely by P3 Indexer via WAL + atomic MANIFEST.json replace, bridged via index_jobs. Consequence: Concurrent readers never lock writers and critical last-slot team acceptance uses BEGIN IMMEDIATE + CHECK(filled <= slots).

ADR-002 (Multi-Process & Decoupled API Structure): Run 7 supervised OS processes (P0–P6) separating HTTP UI (P1), extraction (P2), single-writer indexing (P3), snapshot search (P4), BM25F scoring (P5), and YouTube integration (P6) over thread-locked authenticated JSON/TCP IPC sockets. Consequence: Slow PDF parsing or external YouTube failures never stall FastAPI HTTP responses.

ADR-003 (Authentication, RBAC & Upload Security): Hash passwords with bcrypt (cost 12); use HMAC-signed SessionMiddleware cookies (8h TTL, same_site='lax'); lock registration to role='student' (admin created strictly via manage.py CLI); validate uploads with extension allowlist, streaming 20 MB limit, binary magic bytes, SHA-256 deduplication, and UUID storage paths.
```

## S2.6 · Foundational Principles Behind the Architecture
**HTML Evidence Page (GitHub):** `https://github.com/Aryan-Patil01/campusconnect/blob/main/docs/s2_html/S2.6_foundational_principles.html`  
**Local HTML File:** `docs/s2_html/S2.6_foundational_principles.html`

```text
1. Data Structures & Information Retrieval (E1 DocMind/RankLogic): Inverted indexing, byte-offset direct dictionary slicing, fixed-width <IHHH> structs, K-way segment merging, deterministic tokenization/stemming, and multi-field BM25F ranking with collection-wide pre-filter IDF statistics.
2. Database Management Systems (E2 DataVault): ER modeling, 3NF normalization, foreign-key/CHECK/partial-unique constraints, B-tree indexing, WAL MVCC-style concurrent reads, BEGIN IMMEDIATE serialized locking, and batched WHERE id IN (...) queries avoiding N+1 overhead.
3. Operating Systems (E3 ProcessCore): Process lifecycle management (Windows spawn), GIL bypass via OS isolation, heterogeneous IPC (private duplex Pipes + TCP Sockets + shared-memory heartbeats), producer-consumer dispatching, deadlock avoidance, RefCount memory reclamation, and log-based atomic crash recovery.
4. Web Technology & Software Engineering (E4 WebVerse): REST/HTTP status semantics, server-side rendering, cookie RBAC, defense-in-depth (XSS/SQLi/magic-bytes), external fault-isolation circuit breaker, frozen API/IPC contracts, and automated multi-suite pytest verification (411 passing checks).
```

## S2.7 · Unresolved Questions and Next Action
**HTML Evidence Page (GitHub):** `https://github.com/Aryan-Patil01/campusconnect/blob/main/docs/s2_html/S2.7_unresolved_questions_and_next_action.html`  
**Local HTML File:** `docs/s2_html/S2.7_unresolved_questions_and_next_action.html`

```text
Explicit Known Constraints & Design Boundaries Recorded at S2 Exit:
• Scanned Image PDFs: Heavy OCR dependencies (e.g., Tesseract) are out of scope; scanned PDFs gracefully fall back to metadata_only indexing (title/tags/course code remain searchable).
• Positional Phrase Queries: Exact quoted phrase offsets were excluded to keep postings compact (10-byte <IHHH>); multi-term BM25F relevance handles campus queries accurately.
• Local Dev Cookie Flag: SessionMiddleware currently keeps https_only=False for localhost:8000 demonstrations and must flip to https_only=True behind a TLS proxy in production deployment.
• External API Quota Limits: YouTube Data API v3 free quota (10,000 units/day) is protected via 24h web_cache, course-code skip regex, and automatic 300s circuit-breaker fallback.

Immediate Next Actions (S2 -> S3/Implementation Handoff):
1. Freeze the 14-table SQLite DDL, ER diagram, and REST/IPC JSON schemas in Stage S3 (Data Model & API Design).
2. Execute Sprint 2 module implementation, unit/concurrency/crash testing (411 pytest checks), and benchmark verification (manage.py benchmark).
3. Complete Review 4 / Gate 3 deliverables and prepare Sprint 3 UAT & release deployment documentation.
```
