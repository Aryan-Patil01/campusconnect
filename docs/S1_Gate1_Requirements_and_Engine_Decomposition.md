# S1 Functional Requirements Engineering
## Detailed Engine Decomposition & Requirements Workbook — CampusConnect

---

## Common Team Information

| Field | Student Entry |
|---|---|
| **Team No.** | 04 |
| **Project Theme / Title** | Multiprocessing Search Engine and Persistent Index — **CampusConnect** |
| **Guide Name** | Manasi S |
| **Date Prepared** | 01 December 2026 |

| Sl. No. | SRN | Student Name | Engine Owned |
|---:|---|---|---|
| 1 | `[Enter SRN]` | **Vikas Betageri** | `E1` — Indexing, Search & BM25F Ranking (`DocMind / RankLogic`) |
| 2 | `[Enter SRN]` | **Laviza Maniyar** | `E2` — Relational Data, Validation & Traceability (`DataVault`) |
| 3 | `[Enter SRN]` | **Namrata Suryavanshi** | `E3` — Multi-Process Orchestration & IPC (`ProcessCore`) |
| 4 | `[Enter SRN]` | **Aryan Sunil Patil** | `E4` — Web Interface, Auth & External Integration (`WebVerse`) |

---

## SECTION A — DETAILED ENGINE DECOMPOSITION
### Proposed Engine Summary — Before Requirements

| Engine ID | Proposed Engine Name | Major Course Covered | Technical Problem Owned | Primary Responsibility | Primary Student Owner |
|---|---|---|---|---|---|
| **E1** | Indexing, Search & BM25F Ranking (`DocMind / RankLogic`) | DSA + Document Processing | Text extraction, custom inverted index construction, postings lookup, segment merging, and per-category BM25F ranking | Parse PDF/DOCX/PPTX/TXT, tokenize/stem text, write immutable `<IHHH` index segments + WAL, reload snapshots, and rank search candidates | **Vikas Betageri** |
| **E2** | Relational Data, Validation & Traceability (`DataVault`) | DBMS + Software Engineering / SDLC | Reliable ACID storage, input/constraint validation, concurrent slot locking, durable job ledger, and test traceability | Maintain 14-table SQLite WAL schema, enforce SHA-256 dedup & `BEGIN IMMEDIATE` team slot locks, store audit/job history, and maintain RTM + benchmarks | **Laviza Maniyar** |
| **E3** | Multi-Process Orchestration & IPC (`ProcessCore`) | Operating Systems | Process lifecycle supervision, IPC channels, synchronization, single-writer isolation, and crash recovery | Spawn & supervise `P0–P6`, monitor shared-memory heartbeats, route worker jobs over private OS pipes, manage authenticated TCP sockets, and restart crashed processes | **Namrata Suryavanshi** |
| **E4** | Web Interface, Auth & External Integration (`WebVerse`) | Web Technologies + Computer Networks | Client-server REST/SSR communication, role/ownership authentication, live polling, and failure-isolated external APIs | Expose 27 JSON APIs + 17 HTML views, enforce `bcrypt` & signed cookie RBAC, guard uploads/downloads, and isolate YouTube Data API v3 (`P6`) | **Aryan Sunil Patil** |

---

## EVIDENCE 1 OF 7 — SOFTWARE REQUIREMENTS SPECIFICATION (SRS)

### 1. Functional Requirements (FR)

| FR ID | Description | Priority | Source Need (from S0) |
|---|---|---|---|
| **FR-01** | The system shall provide unified grouped search across Academic Resources (`R-`), Student Marketplace (`M-`), Project Teams (`P-`), and Campus Events (`E-`) from a single query. | **Mandatory** | Students must search 4+ fragmented apps separately |
| **FR-02** | The system shall normalize and tokenize queries identically at index time and search time, and provide prefix autocomplete suggestions (`/api/suggest`). | **Mandatory** | Chat searches fail on hyphens, casing, and term variants |
| **FR-03** | The system shall support faceted filtering by category, college, semester, and maximum price while keeping collection-wide relevance statistics unchanged. | **Mandatory** | Students cannot filter scattered posts by college, semester, or budget |
| **FR-04** | The system shall rank candidates using a BM25F-lite formula with field weights (`3×` title, `2×` tags, `1×` body), per-category statistics (`N`, `avgdl`), and a `0.5×` penalty for closed team posts. | **Mandatory** | Existing platforms lack relevance ranking |
| **FR-05** | The system shall build and maintain a custom on-disk inverted index using sorted term dictionaries (`terms.jsonl`), packed binary postings (`<IHHH`), incremental delta segments, and K-way merging. | **Mandatory** | Fast, self-built persistent retrieval without external search engines |
| **FR-06** | The system shall record index mutations in a Write-Ahead Log (`wal.log`), commit via atomic `MANIFEST.json` swaps (`MANIFEST.prev.json`), and recover cleanly across crashes/restarts. | **Mandatory** | Need persistent search index that survives restarts with zero data loss |
| **FR-07** | The system shall allow students to upload study resources (`PDF`, `DOCX`, `PPTX`, `TXT`, `MD` `<= 20 MB`), validate extension & magic bytes, reject duplicate SHA-256 hashes (`409`), store under UUID paths, and extract/index text asynchronously. | **Mandatory** | Academic notes are scattered and hard to rediscover |
| **FR-08** | The system shall allow students to create, edit, and mark marketplace listings as `sold` (enqueuing an index delete tombstone) and restrict seller contact reveal to authenticated users. | **Mandatory** | No centralized, privacy-safe component marketplace |
| **FR-09** | The system shall allow students to post team vacancies with role slot counts, submit "Request to Join", and accept/reject/withdraw requests atomically using `BEGIN IMMEDIATE` transactions, auto-closing posts when all slots fill. | **Mandatory** | Team requirements buried in chats; duplicate slot claims possible |
| **FR-10** | The system shall enforce role-based authentication (`student`, `admin`) and DB row ownership checks (`seller_id`, `owner_id`) using `bcrypt` hashes and signed session cookies. | **Mandatory** | Protect user uploads, contact details, team decisions, and admin controls |
| **FR-11** | The system shall orchestrate 7 cooperating OS processes (`P0–P6`) over private OS pipes, authenticated TCP IPC sockets, and shared-memory heartbeats, auto-restarting crashed children with exponential backoff. | **Challenge** | CPU-heavy extraction and external I/O must never block search |
| **FR-12** | The system shall maintain a durable SQLite `index_jobs` ledger so unfinished extraction/indexing tasks survive worker crashes and retry cleanly. | **Challenge** | Prevent silent upload loss if a background worker dies |
| **FR-13** | The system shall fetch up to 3 YouTube video tutorial suggestions in an isolated external process (`P6`) with skip rules, `2s` timeout, 24-hour SQLite `web_cache`, circuit breaker (`3` failures), and fallback links. | **Challenge** | Complement campus search without letting third-party APIs degrade it |
| **FR-14** | The system shall provide a Student Dashboard (`/dashboard`) and Admin Console (`/admin`) for event publishing (`draft`/`published`/`unpublished`), abuse report moderation, live `/health` telemetry, and manual index flush (`/api/admin/commit`). | **Challenge** | Complete end-to-end operational control for students and admins |
| **FR-15** | The system shall benchmark the custom inverted index against in-memory full scan and SQLite `LIKE` baselines across 1,000, 5,000, and 20,000 documents using repeatable metrics. | **Challenge** | Empirical proof of index performance against baselines |

### 2. Non-Functional Requirements (NFR)

| NFR ID | Description | Category | Measurable Target |
|---|---|---|---|
| **NFR-01** | **Ranking mathematical correctness** | Reliability / Correctness | BM25F-lite scores reproduce worked specification values (`R-012 = 4.945`, `E-005 = 6.371` within `±0.002`) across `100%` of scoring unit tests (`test_scoring.py`). |
| **NFR-02** | **Zero double-booking of exclusive team slots** | Concurrency / Reliability | `0` over-allocated role slots across concurrent `accept_request` race tests (`test_race_accept.py` — 1 succeeds `200`, concurrent contender receives `409`). |
| **NFR-03** | **Data integrity & upload validation** | DBMS / Security | `100%` of malformed extensions, spoofed magic bytes, oversized (`> 20 MB`), empty (`0 B`), and duplicate SHA-256 uploads rejected; `0` SQL f-strings in API/repo code. |
| **NFR-04** | **Search latency performance** | Performance | Measured via `manage.py benchmark` on 1k/5k/20k corpora: `< 1 ms` mean at 1k docs (`0.46 ms`), `< 5 ms` at 5k (`4.11 ms`), `< 2 ms` on rare terms at 20k; all numbers reported honestly as measured. |
| **NFR-05** | **Index durability & crash recovery** | OS / Fault Tolerance | `100%` of WAL-committed documents recovered without corruption across simulated crash points (`test_crash_recovery.py`) and live search/worker kill tests. |
| **NFR-06** | **Security & role-based access control** | Security | `100%` unauthorized requests to student/owner/admin routes denied (`401`/`403`/`303`); seller contact details hidden from guests; secrets loaded strictly from git-ignored `.env`. |
| **NFR-07** | **External failure isolation & honest degradation** | Network / Availability | `/api/web` enforces `2s` API timeout and 3-failure circuit breaker (`300s` cooldown); external outage never blocks or delays `/api/search`; cached vs. fallback results clearly indicated. |
| **NFR-08** | **Modular engine maintainability** | Maintainability | All 4 engines (`E1–E4`) have documented responsibilities, frozen interfaces (`docs/api_contracts.md`), and `0` cross-layer DB violations in routers. |
| **NFR-09** | **Traceability & verification coverage** | Software Engineering | `100%` of FRs/NFRs linked in RTM to acceptance criteria and executable tests (`411` passing pytest checks). |
| **NFR-10** | **Usability & live state transparency** | Usability | Uploaded resources show live `index_state` transitions (`queued -> processing -> indexed`), grouped search clearly distinguishes `R/M/P/E` + `"Powered by YouTube"`, and Swagger `/docs` is live. |

---

## EVIDENCE 2 OF 7 — USE CASES / USER STORIES

### 1. Use Case / User Story Table

| ID | Actor | Description / User Story | Main Flow | Boundary Flow | Exception Flow |
|---|---|---|---|---|---|
| **UC-01** | Guest, Student, Admin | Register / Login and manage session access (`E4`, `E2`). | Submit email + password → validate bcrypt hash → issue signed session cookie → redirect to `/search` or `/admin`. | Password length `= 8` chars accepted; length `= 7` chars rejected (`422`). | Unknown email or wrong password → generic `401` (*"Email or password is incorrect."*). Duplicate email → `409`. |
| **UC-02** | Guest, Student, Faculty | Perform unified grouped campus search & filter results (`E4`, `E1`, `E3`). | Enter query `q` → `P4` tokenizes & gathers postings → `P5` scores BM25F → `E2` hydrates live DB details → render grouped `R/M/P/E` + YouTube (`P6`). | Empty/whitespace query returns `0` items cleanly with `0` IPC calls; `price_max = 0` shows only free items. | `P4` unreachable → `503 search_unavailable`; `P5` down → `status="partial"` unranked results; `P6` down → fallback link. |
| **UC-03** | Registered Student | Upload academic study resource & track indexing (`E4`, `E2`, `E3`, `E1`). | Select file + metadata → `validate_upload` → SHA-256 check → UUID store → insert `resources` + `index_jobs` → `P2` extracts → `P3` indexes. | File size `= 20 MB` (`20,971,520 B`) accepted; `20 MB + 1 B` or `0 B` rejected (`422`). | Spoofed magic bytes → `422`; identical SHA-256 hash → `409 duplicate_file`; scanned PDF with no text → `metadata_only` fallback. |
| **UC-04** | Registered Student | Download or bookmark a resource & report inappropriate items (`E4`, `E2`). | Open `/resources/{id}` → click Download (`GET /download`) or Toggle Bookmark (`POST /bookmark`) or submit Report (`POST /api/reports`). | Repeated bookmark toggles state idempotently between saved and unsaved. | Unauthenticated caller → `401`/`303 -> /login`; missing resource ID → `404`. |
| **UC-05** | Registered Student, Listing Owner | Create, edit, and mark marketplace listing as sold (`E4`, `E2`, `E1`). | Seller submits listing (`price_inr >= 0`) → indexed by `P3`; when sold, owner sends `PATCH {"status":"sold"}` → emits `'delete'` job tombstone. | `price_inr = 0` accepted for free/swap items; `price_inr = -1` rejected (`CHECK`). | Non-owner attempting `PATCH` → `403 Forbidden`; invalid status → `422`. |
| **UC-06** | Registered Student | Reveal seller contact details on a marketplace listing (`E4`, `E2`). | Logged-in student clicks "Contact Seller" (`POST /api/listings/{id}/contact`) → log unique `contact_events` row → reveal seller contact value. | Second click by same buyer succeeds idempotently without duplicate `contact_events` row. | Unauthenticated guest → blocked (`401`); listing not active → `409`. |
| **UC-07** | Team Lead (Student) | Post project/hackathon team vacancy with role slots (`E4`, `E2`, `E1`). | Owner enters project title, `team_size`, and roles (`role_name`, `slots`) → atomic insert into `team_posts` + `team_roles` + `index_jobs`. | `team_size` boundary `2` and `10` accepted; `1` or `11` rejected. | Missing roles or invalid integrity → `ROLLBACK` + `422`. |
| **UC-08** | Registered Student, Team Lead | Request to join a team and accept/reject/withdraw atomically (`E2`, `E4`, `E1`). | Student submits `POST /requests` → Owner runs `PATCH /requests/{id}` (`accept`/`reject`) inside `BEGIN IMMEDIATE` → slot incremented; full team auto-closes. | Accepting the final free slot (`open_slots == 0`) closes post and re-indexes (`0.5×` score). Concurrent second accept rejected (`409`). | Duplicate pending request → `409`; requesting own post → `409 self_request`; non-owner accept → `403`. |
| **UC-09** | Registered Student | Manage owned items and join requests via Student Dashboard (`E4`, `E2`). | Open `GET /dashboard` → view uploaded resources, marketplace listings (+ inquiry counts), posted/joined teams, and incoming/outgoing requests. | Student with 0 items sees clean empty states without errors. | Guest redirected to `/login`; Admin redirected to `/admin`. |
| **UC-10** | System (`P0`, `P2`, `P3`, `P4`) | Supervise processes, flush delta segments & recover from crashes (`E3`, `E1`). | `P2` pulls queued jobs over pipe → writes spool JSON → `P3` appends `wal.log`, writes segment, swaps `MANIFEST.json` atomically → notifies `P4` reload. | Worker killed mid-job → supervisor detects missed beat, requeues job (`attempts+1`), and respawns worker. | Half-written segment missing `segment.meta.json` ignored on startup; WAL replayed idempotently. |
| **UC-11** | Administrator | Publish events, moderate reports & flush index manually (`E4`, `E2`, `E3`). | Login via `/admin/login` → create/publish event (`E-`) or action report (hides item & deletes from index) or click Commit (`POST /api/admin/commit`). | Publishing updates `status='published'` and queues `'E'` `'add'` index job immediately. | Student calling `/api/admin/*` → `403 Forbidden`. |
| **UC-12** | System (`P6` + YouTube API) | Fetch external video recommendations with cache & fallback (`E4`). | Receive `{"type":"web","q":...}` → check skip rules & circuit breaker → check `web_cache` (24h TTL) → call YouTube API (`2s` timeout) → cache & reply. | Query length `4` chars (`"esp32"` len 5) allowed; `<= 3` chars (`"py"`) or course code (`"CS301"`) skipped. | `3` failures in `300s` or `403 quotaExceeded` opens circuit breaker → returns cached or fallback link. |

### 2. Use Case Diagram

```mermaid
flowchart LR
    Guest["Guest / Visitor"]
    Student["Registered Student"]
    Owner["Team Lead / Listing Owner"]
    Admin["Administrator"]
    Sys["System Workers (P0-P5)"]
    YT["«external» YouTube Data API v3"]

    subgraph CampusConnect ["CampusConnect System Boundary"]
        UC01(["UC-01: Register / Login & Session RBAC"])
        UC02(["UC-02: Grouped Campus Search & Filters"])
        UC03(["UC-03: Upload Resource & Async Extract"])
        UC04(["UC-04: Download, Bookmark & Report"])
        UC05(["UC-05: Create, Edit & Mark Listing Sold"])
        UC06(["UC-06: Reveal Seller Contact"])
        UC07(["UC-07: Post Team Vacancy & Role Slots"])
        UC08(["UC-08: Request Join & Atomic Accept/Reject"])
        UC09(["UC-09: View Student Dashboard"])
        UC10(["UC-10: Supervise, Flush Delta & Recover"])
        UC11(["UC-11: Admin Events, Moderation & Commit"])
        UC12(["UC-12: Fetch YouTube Videos & Fallback"])
    end

    Guest --> UC01
    Guest --> UC02
    Student --> UC01
    Student --> UC02
    Student --> UC03
    Student --> UC04
    Student --> UC05
    Student --> UC06
    Student --> UC08
    Student --> UC09
    Owner --> UC05
    Owner --> UC07
    Owner --> UC08
    Admin --> UC11
    Sys --> UC10
    UC12 --> YT
    UC02 -. "«extend»" .-> UC12
    UC03 -. "«include»" .-> UC10
```

---

## EVIDENCE 3 OF 7 — ACCEPTANCE CRITERIA SHEET

| Requirement ID | Acceptance Criteria | Test / Verification Method |
|---|---|---|
| **FR-01** | Querying `"ESP32"` returns grouped items across `resources`, `marketplace`, `projects`, and `events` whenever matching live docs exist. | API & pipeline tests (`test_api_search.py`, `test_search_pipeline.py`) |
| **FR-02** | Hyphenated/mixed-case queries (`"ESP-32"`, `"esp32"`) normalize identically and return matching docs; `/api/suggest` returns prefix hits. | Tokenizer & search tests (`test_tokenizer.py`, `test_search_service.py`) |
| **FR-03** | Filtering by `college`, `semester`, or `price_max` narrows candidates without altering raw BM25F scores (collection stats computed pre-filter). | Filter & invariant tests (`test_search_service.py`) |
| **FR-04** | Worked spec cases reproduce `R-012 = 4.945` and `E-005 = 6.371` (`±0.002`); closed team posts receive `0.5×` multiplier. | BM25F unit suite (`test_scoring.py`) |
| **FR-05** | `SegmentWriter` writes sorted `terms.jsonl`, packed `<IHHH` `postings.bin`, `docs.jsonl`, and `segment.meta.json`; `merge_segments` compacts tombstones. | Segment & indexer tests (`test_segment.py`, `test_indexer.py`) |
| **FR-06** | Simulated crashes before/after segment rename or manifest swap recover all committed docs via WAL replay; incomplete segments are cleaned up. | Crash recovery suite (`test_crash_recovery.py`) |
| **FR-07** | Valid `<= 20 MB` files pass magic-byte check, reject `409` on duplicate SHA-256, store under UUID path, and transition `queued -> indexed` via `P2`/`P3`. | Upload & polling BVA tests (`test_resources.py`, `test_resource_polling.py`) |
| **FR-08** | Only `seller_id` can edit or mark listing `"sold"`; `"sold"` deletes from index; `/contact` requires login and records `contact_events`. | Marketplace tests (`test_listings.py`, `test_listing_and_project_ui.py`) |
| **FR-09** | Only `owner_id` can accept/reject; accepting fills role slot atomically inside `BEGIN IMMEDIATE` and closes post on last slot; concurrent accept gets `409`. | Team & concurrency race tests (`test_teams.py`, `test_race_accept.py`) |
| **FR-10** | Unauthenticated writes return `401`; non-owner/student admin calls return `403`; registration enforces `len >= 8` and forces `'student'` role. | Auth & RBAC verification tests (`test_admin_system_status.py`) |
| **FR-11** | `python run_all.py` starts `P0–P6` healthy; killing a worker or search process triggers automatic respawn & `"Index recovered"` without losing queued jobs. | Supervisor & live kill-and-recover check (`test_c2.py`, `test_ipc.py`) |
| **FR-12** | Interrupted `processing` jobs are reset to `pending` and retried (`attempts` incremented) on worker crash/restart. | Durable job tests (`test_jobs.py`, `test_worker.py`) |
| **FR-13** | Course codes (`"CS301"`) & `< 4` char single tokens skipped; 3 errors open 300s circuit; valid hit caches 24h in `web_cache`; fallback link always available. | External process tests (`test_external_process.py`) + live API check |
| **FR-14** | Admin publishes/unpublishes events (`E-`), actioned reports hide & tombstone targets, `/dashboard` shows user-scoped records, `/api/admin/commit` flushes segments. | Admin & UI verification (`test_events.py`, `test_admin_system_status.py`) |
| **FR-15** | Benchmark script confirms identical result sets between baseline A (`full_scan`) and C (`inverted_index`) before timing 1k/5k/20k corpora. | Automated benchmark (`python manage.py benchmark --quick`) |
| **NFR-01 – NFR-10** | All 411 tests pass (`pytest -q`), 0 double-bookings occur, 0 API SQL f-strings exist, and RTM maps 100% requirements to evidence. | Full `pytest` suite (`411 passed`) + Security Gate |

---

## EVIDENCE 4 OF 7 — REQUIREMENT PRIORITY TABLE

| Requirement ID | Description | Priority | Justification |
|---|---|---|---|
| **FR-01** | Unified grouped search across `R/M/P/E` | **Mandatory** | Core MVP capability directly solving S0's fragmented campus search problem. |
| **FR-02** | Query normalization & prefix autocomplete | **Mandatory** | Ensures consistent matching (`ESP-32` == `esp32`) across index and query paths. |
| **FR-03** | Faceted filters with pre-filter stats | **Mandatory** | Essential for filtering by college, semester, and price without distorting BM25F. |
| **FR-04** | Per-category BM25F-lite ranking | **Mandatory** | Core relevance mechanism (RankLogic / DSA requirement). |
| **FR-05** | Custom persistent binary inverted index | **Mandatory** | Core theme requirement: custom dictionary, binary postings, segments, and merge. |
| **FR-06** | WAL logging & atomic manifest crash recovery | **Mandatory** | Guarantees persistence and crash-safety across restarts. |
| **FR-07** | Resource upload, validation & async extraction | **Mandatory** | Powers the Academic Resource Hub safely against spoofing & duplicates. |
| **FR-08** | Marketplace listing, tombstone & contact privacy | **Mandatory** | Delivers safe campus hardware trading without privacy leaks. |
| **FR-09** | Team Finder with `BEGIN IMMEDIATE` slot locking | **Mandatory** | Critical ACID demonstration preventing concurrent double-booking. |
| **FR-10** | Role & ownership authentication (`bcrypt`/cookies) | **Mandatory** | Required security perimeter across all user and admin actions. |
| **FR-11** | 7-process supervisor (`P0–P6`) & auto-restart | **Challenge** | Demonstrates OS process management, IPC mechanisms, and fault tolerance live. |
| **FR-12** | Durable `index_jobs` job ledger | **Challenge** | Ensures zero lost uploads across worker crashes. |
| **FR-13** | Isolated YouTube Data API v3 (`P6`) + cache | **Challenge** | Adds external learning links without risking internal search stability/latency. |
| **FR-14** | Student Dashboard, Admin Console & manual commit | **Challenge** | Completes user self-service and moderation workflows for live demo. |
| **FR-15** | Multi-corpus benchmark (`A vs B vs C`) | **Challenge** | Quantitative proof comparing custom inverted index vs. scan and SQL `LIKE`. |

---

## EVIDENCE 5 OF 7 — REQUIREMENTS TRACEABILITY MATRIX (RTM)

### 1. Traceability Chain

| Req ID | Source Need (S0) | Use Case | Owning Engine & Owner | Design Ref (S2–S4) | Acceptance & Test Ref (S6) | Status |
|---|---|---|---|---|---|---|
| **FR-01** | Unified search across silos | `UC-02` | `E1/E4` — Vikas Betageri & Aryan Patil | `design.md` §5.3, §17.4a | `test_api_search.py`, `test_search_pipeline.py` | Verified |
| **FR-02** | Consistent query normalization | `UC-02` | `E1` — Vikas Betageri | `docmind/tokenizer.py` (§12.2) | `test_tokenizer.py` | Verified |
| **FR-03** | College/sem/price filtering | `UC-02` | `E1/E4` — Vikas Betageri | `search_service.py` facet filters | `test_search_service.py` | Verified |
| **FR-04** | Relevance-ordered results | `UC-02` | `E1` — Vikas Betageri | `processcore/scoring.py` (§12.5) | `test_scoring.py`, `test_search_quality.py` | Verified |
| **FR-05** | Custom persistent disk index | `UC-10` | `E1` — Vikas Betageri | `docmind/index/segment.py` (§12.3) | `test_segment.py`, `test_indexer.py` | Verified |
| **FR-06** | Crash-safe index recovery | `UC-10` | `E1/E3` — Vikas Betageri & Namrata S | `wal.py`, `manifest.py`, `recovery.py` | `test_crash_recovery.py` | Verified |
| **FR-07** | Centralized resource sharing | `UC-03, UC-04` | `E1/E2/E4` — Vikas, Laviza, Aryan | `docmind/storage.py`, `resources.py` | `test_resources.py`, `test_resource_polling.py` | Verified |
| **FR-08** | Campus component marketplace | `UC-05, UC-06` | `E2/E4` — Laviza Maniyar & Aryan Patil | `datavault/repos/listings.py` | `test_listings.py` | Verified |
| **FR-09** | Teammate finder without races | `UC-07, UC-08` | `E2` — Laviza Maniyar | `datavault/repos/teams.py` (§8.2) | `test_teams.py`, `test_race_accept.py` | Verified |
| **FR-10** | Role-based access & privacy | `UC-01, UC-09` | `E4/E2` — Aryan Patil & Laviza Maniyar | `auth.py`, `admin.py`, `app.py` | `test_listing_and_project_ui.py` | Verified |
| **FR-11** | Non-blocking multi-process OS | `UC-10` | `E3` — Namrata Suryavanshi | `supervisor.py`, `ipc.py`, `heartbeat.py` | `test_ipc.py`, `test_c1.py`, `test_c2.py`, `test_c4.py` | Verified |
| **FR-12** | Durable upload-to-index pipeline | `UC-03, UC-10` | `E2/E3` — Laviza Maniyar & Namrata S | `repos/jobs.py`, `worker.py` | `test_jobs.py`, `test_worker.py` | Verified |
| **FR-13** | Isolated YouTube recommendations | `UC-12` | `E4` — Aryan Sunil Patil | `webverse/external/external_process.py` | `test_external_process.py` + live API test | Verified |
| **FR-14** | Student dashboard & admin console | `UC-09, UC-11` | `E4/E2` — Aryan Patil & Laviza Maniyar | `auth.py`, `admin.py`, `events.py` | `test_events.py`, `test_admin_system_status.py` | Verified |
| **FR-15** | Benchmark vs. baselines | All | `E2/E1` — Laviza Maniyar & Vikas Betageri | `manage.py benchmark`, `baselines/` | `results/benchmark.csv`, `benchmark.png` | Verified |
| **NFR-01..10** | Correctness, ACID, latency, security | All | `E1–E4` — All Owners | `docs/PROJECT_REPORT_AND_WORKBOOK.md` | Full suite: **411 passed** (`pytest -q`) | Verified |

### 2. S0 Need to Requirement Mapping

| S0 Need / Pain Point | Requirement IDs | Use Cases · Engines |
|---|---|---|
| Fragmented search across 4+ disconnected apps | `FR-01`, `FR-02`, `FR-03`, `NFR-04` | `UC-02` · `E1, E3, E4` |
| No relevance ranking (chronological chats) | `FR-04`, `FR-05`, `NFR-01` | `UC-02` · `E1` |
| Notes scattered in personal drives & buried in chats | `FR-07`, `FR-12`, `NFR-03`, `NFR-10` | `UC-03, UC-04` · `E1, E2, E3, E4` |
| Unsearchable hardware swaps & exposed phone numbers | `FR-08`, `FR-10`, `NFR-06` | `UC-05, UC-06` · `E2, E4` |
| Buried team posts & concurrent double-claim of last slot | `FR-09`, `NFR-02` | `UC-07, UC-08` · `E2, E4` |
| Ephemeral events, abuse reports & manual workflow | `FR-14`, `FR-10`, `NFR-06` | `UC-09, UC-11` · `E2, E4` |
| CPU-heavy extraction / external APIs stalling search or crashes losing data | `FR-06`, `FR-11`, `FR-13`, `NFR-05`, `NFR-07` | `UC-10, UC-12` · `E3, E1, E4` |
| Measurable proof against baselines & engineering traceability | `FR-15`, `NFR-08`, `NFR-09` | All · `E1–E4` |

### 3. Test Case and Verification Register

| Test / Review ID | Scenario (Normal / Boundary / Exception) | Requirements Covered · Engine |
|---|---|---|
| **TC-01** (`test_scoring.py`) | Normal: single/multi-term BM25F scores reproduce `R-012 = 4.945`, `E-005 = 6.371`. Boundary: `df_t=0`, `N=0`, `avgdl=0` return safe values without division errors. | `FR-04`, `NFR-01` · `E1` |
| **TC-02** (`test_tokenizer.py`) | Normal/Boundary: `"ESP-32"` & `"esp32"` normalize identically; stop words dropped; length 1 tokens handled cleanly. | `FR-02` · `E1` |
| **TC-03** (`test_search_service.py`) | Normal: multi-segment lookup applies newest-segment-wins & drops tombstones; college/semester/price_max filters preserve pre-filter `df_cat`. | `FR-01`, `FR-03`, `FR-05` · `E1` |
| **TC-04** (`test_search_service.py`) | Exception: `ranking_conn=None` (`P5` down) degrades gracefully to `status="partial"` unranked candidates. | `FR-11`, `NFR-07` · `E1, E3` |
| **TC-05** (`test_segment.py`, `test_indexer.py`) | Normal/Boundary: binary `<IHHH` pack/unpack, TF cap at `65535` (`uint16`), K-way `merge_segments` strips stale copies and tombstones. | `FR-05` · `E1` |
| **TC-06** (`test_crash_recovery.py`) | Exception: simulated crashes mid-segment write, before/after rename, and manifest swap recover 100% of committed docs via WAL. | `FR-06`, `NFR-05` · `E1, E3` |
| **TC-07** (`test_resources.py`) | Boundary/Security: `0 B` & `20 MB + 1 B` rejected (`422`), `20 MB` `%PDF` accepted; spoofed magic bytes rejected; duplicate SHA-256 returns `409`. | `FR-07`, `NFR-03` · `E1, E2, E4` |
| **TC-08** (`test_listings.py`) | Normal/Security: seller updates price & marks `"sold"` (enqueues `'M'` delete job); non-owner edit denied (`403`); contact reveal requires auth. | `FR-08`, `NFR-06` · `E2, E4` |
| **TC-09** (`test_race_accept.py`) | Concurrency/Boundary: two threads concurrently accept two requests for the final remaining role slot (`BEGIN IMMEDIATE`) — 1 succeeds, 1 gets conflict, `filled == slots`. | `FR-09`, `NFR-02` · `E2` |
| **TC-10** (`test_teams.py`) | Normal/Exception: duplicate pending request rejected (`409`); self-request blocked (`409`); post auto-closes when `SUM(slots - filled) == 0`. | `FR-09` · `E2, E4` |
| **TC-11** (`test_external_process.py`) | Boundary/Exception: `"CS301"` and `< 4`-char single token skipped; 3 failures in `300s` or `403 quotaExceeded` trips circuit breaker; 24h `web_cache` serves hits. | `FR-13`, `NFR-07` · `E4` |
| **TC-12** (`test_api_search.py`) | Integration/Exception: `P1` serializes IPC via `_search_lock`, retries once on socket reset, maps `P4` outage to `503 search_unavailable`. | `FR-01`, `FR-11` · `E3, E4` |
| **TC-13** (`test_search_pipeline.py`) | Integration: upload/add → `P2` worker extract → spool JSON → `P3` delta commit → `P4` reload → item appears in `/api/search`. | `FR-01`, `FR-07`, `FR-12` · `E1–E4` |
| **TC-14** (`test_c1.py`, `test_c4.py`) | Concurrency: 50 concurrent reader threads execute `handle_search()` safely while `IndexSnapshot` swaps atomically without locks. | `FR-05`, `FR-11`, `NFR-05` · `E1, E3` |
| **TC-15** (`test_c2.py`, `test_jobs.py`) | Concurrency/Recovery: killed worker loses 0 jobs; `index_jobs` marks interrupted `processing` job back to `pending` and retries (`attempts+1`). | `FR-12`, `NFR-05` · `E2, E3` |
| **TC-16** (`test_admin_system_status.py`, `test_events.py`) | Security/Admin: student blocked from `/admin/*` (`403`/`303`); admin publishes events, actions reports (hides item), inspects heartbeats, triggers `/commit`. | `FR-10`, `FR-14`, `NFR-06` · `E2, E4` |
| **TC-17** (`manage.py benchmark`, `test_search_quality.py`) | Performance/Quality: verifies identical document sets across A & C, records 1k/5k/20k latencies (`results/benchmark.csv`), confirms title matches outrank body matches. | `FR-15`, `NFR-04`, `NFR-01` · `E1, E2` |
| **R-01** | Architecture Review: confirms each of the 4 engines owns clear input/output boundaries and frozen IPC/API contracts (`docs/api_contracts.md`). | `NFR-08` · All Engines |
| **R-02** | RTM & Security Review: confirms 100% traceability from S0 needs to `411` passing pytest checks and completed `REV-1`. | `NFR-09`, `NFR-06` · `E2, E4` |

---

## ENGINE DECOMPOSITION TEMPLATE — STUDENT ENTRY
### 1. Requirement Clustering Sheet

| Cluster ID | Cluster / Responsibility Area | Requirement IDs | Common Technical Responsibility | Engine |
|---|---|---|---|---|
| **C1** | Text extraction, inverted index & BM25F ranking | `FR-02`, `FR-03`, `FR-04`, `FR-05`, `FR-06`, `NFR-01` | Extract text, normalize tokens, build immutable segments + WAL, reload snapshots, score candidates | **E1 — Vikas Betageri** |
| **C2** | Relational persistence, validation & concurrency safety | `FR-07`, `FR-08`, `FR-09`, `FR-12`, `FR-15`, `NFR-02`, `NFR-03`, `NFR-09` | Maintain 14-table SQLite WAL schema, atomic `BEGIN IMMEDIATE` locks, durable job queue, benchmarks & RTM | **E2 — Laviza Maniyar** |
| **C3** | Multi-process OS orchestration, IPC & recovery | `FR-11`, `FR-12`, `NFR-04`, `NFR-05`, `NFR-08` | Supervise `P0–P6`, shared-memory heartbeats, pipes/sockets IPC, single-writer lock, crash respawn | **E3 — Namrata Suryavanshi** |
| **C4** | Web REST/SSR interface, RBAC & YouTube API (`P6`) | `FR-01`, `FR-10`, `FR-13`, `FR-14`, `NFR-06`, `NFR-07`, `NFR-10` | HTTP routing, Jinja2 views, `bcrypt` + signed session RBAC, upload gate, isolated YouTube service | **E4 — Aryan Sunil Patil** |

### 2. Engine Decomposition Matrix

| Engine ID | Engine Name & Owner | Clusters | Primary Technical Responsibility | Inputs | Outputs | State / Data Owned | Core Mechanism / Algorithm | Dependencies / Interface | Failure Cases / Recovery | Primary KPI |
|---|---|---|---|---|---|---|---|---|---|---|
| **E1** | **Indexing, Search & BM25F Ranking (`DocMind / RankLogic`)**<br/>Owner: **Vikas Betageri** | `C1` | Tokenize documents/queries, maintain WAL-backed immutable binary inverted index segments, merge segments, and rank candidates via BM25F-lite | Extracted text/spool files; search query `q` + filters + `top_k`; manifest updates | On-disk segments (`<IHHH` postings, `terms.jsonl`, `docs.jsonl`); grouped ranked `doc_id` + score dicts | In-memory `IndexSnapshot` (`latest`, `readers`, category `N`/`avgdl`), on-disk WAL & segments | Regex tokenizer + stemmer; sorted JSONL dictionary + `<IHHH` binary postings; K-way segment merge; BM25F-lite (`3/2/1`, `K1=1.2`, `B=0.75`) | Receives spool files from `E3` workers; receives IPC queries from `E4`; hydrates IDs via `E2` | Incomplete segment discarded on boot; `wal.log` replayed idempotently; `P5` down -> unranked `partial` reply | `100%` worked BM25F score accuracy; `0` docs lost on crash (`411` suite) |
| **E2** | **Relational Data, Validation & Traceability (`DataVault`)**<br/>Owner: **Laviza Maniyar** | `C2` | Maintain 14-table relational truth in SQLite WAL, validate inputs, enforce SHA-256 uniqueness & atomic `BEGIN IMMEDIATE` team slot locks | Resource, listing & team forms; join accept/reject calls; job state transitions; report actions | Persisted rows; hydrated display maps (`display.get_*`); conflict/integrity errors; benchmark CSV/PNG | `data/campus.db` (14 tables: `users`, `resources`, `listings`, `team_*`, `events`, `reports`, `index_jobs`, `web_cache`) | SQLite `WAL` + `busy_timeout=5000`; parameterized `?` SQL; `BEGIN IMMEDIATE` + `CHECK (filled <= slots)`; partial unique indexes | Called by `E4` routers for CRUD & display batching; polled by `E3` dispatcher for pending `index_jobs` | Duplicate SHA-256/pending request -> `ROLLBACK` + `409`; concurrent last-slot accept -> `ROLLBACK` + `ValueError` | `0` double-booked slots (`test_race_accept.py`); `100%` RTM coverage |
| **E3** | **Multi-Process Orchestration & IPC (`ProcessCore`)**<br/>Owner: **Namrata Suryavanshi** | `C3` | Spawn and monitor `P0–P6`, manage private worker pipes, TCP IPC listeners (`6100–6102`), shared-memory heartbeats, and auto-restart | Child process entry points; shared-memory heartbeat array; `index_jobs`; IPC search/reload messages | Live child PIDs & `/health` status; dispatched pipe jobs; IPC request/reply routing | Process table, backoff counters, `multiprocessing.Array` heartbeats, pipe handles | `multiprocessing` (`spawn`-safe), private `Pipe` per worker, `Listener`/`Client` authkey sockets, exponential backoff | Supervises `E4` (`P1`, `P6`), `E1` (`P3`, `P4`, `P5`), and `P2` workers; updates `E2` `index_jobs` | Worker/Search crash -> beat expires, requeues `processing` job to `pending`, respawns child & reloads snapshot | `100%` worker/search job & index recovery after forced kill |
| **E4** | **Web Interface, Auth & External Integration (`WebVerse`)**<br/>Owner: **Aryan Sunil Patil** | `C4` | Serve REST APIs & HTML views, enforce `bcrypt` & cookie RBAC, validate multipart uploads, and run isolated YouTube search (`P6`) | HTTP browser/Swagger requests; session cookies; `.env` secrets; `P4`/`P6` IPC replies | HTML SSR pages (`17` routes); JSON responses (`27` endpoints + `/health`); uploaded UUID files | Signed cookie session (`user_id`, `role`), `_search_lock`/`_external_lock`, `P6` circuit breaker state | FastAPI + Jinja2; Starlette `SessionMiddleware`; `bcrypt` (`12` rounds); magic-byte upload checks; 2s HTTP timeout + 24h cache + circuit breaker | Authenticates against `E2` SQLite; sends IPC search/web requests over `E3` sockets to `E1`/`P6` | `P4` error -> `503` + auto reconnect retry; YouTube timeout/403 quota -> opens 300s circuit breaker & serves fallback link | `100%` unauthorized requests blocked; `0` internal search impact on `P6` failure |

---

### ENGINE 01 — DESCRIPTION SHEET

| Field | Entry |
|---|---|
| **Engine ID** | `E1` |
| **Engine Name** | **Indexing, Search & BM25F Ranking Engine (`DocMind / RankLogic`)** |
| **Primary Student Owner — SRN** | `[Enter SRN]` |
| **Primary Student Owner — Name** | **Vikas Betageri** |
| **Requirement Cluster(s) / IDs** | `C1` — `FR-02`, `FR-03`, `FR-04`, `FR-05`, `FR-06`, `NFR-01` (supports `FR-01`, `FR-07`, `FR-15`) |
| **Primary KPI** | BM25F score accuracy within `±0.002` of spec worked examples (`4.945`, `6.371`); `0` committed documents lost on crash recovery; rare-term 20k retrieval `< 2 ms`. |
| **Independent Testability** | Testable standalone without HTTP/supervisor via `SegmentWriter`/`Reader`, `load_snapshot`, `handle_search(snapshot, msg, ranking_conn=None)`, and `score_document` (`test_scoring.py`, `test_segment.py`, `test_search_service.py`, `test_crash_recovery.py`). |
| **Owner's Individual Deliverables** | `docmind/tokenizer.py`, `docmind/extract/*`, `docmind/index/*` (`segment.py`, `wal.py`, `manifest.py`, `recovery.py`), `docmind/inspect.py`, `processcore/scoring.py`. |

#### A. Engine Purpose and Description
Extracts text from uploaded campus documents, normalizes terms via deterministic tokenization and light stemming, stores postings in immutable WAL-backed binary disk segments, serves lock-free read-only index snapshots, and scores candidates per category using BM25F-lite.

#### B. Technical Responsibility and Boundary
* **Primary Responsibility:** Document parsing, dictionary/postings serialization, incremental delta merging, crash recovery, postings union, facet filtering, and BM25F scoring.
* **What This Engine Owns:** Tokenizer rules (`stopwords.txt`, `aliases.json`), `<IHHH` binary segment format, `wal.log`, `MANIFEST.json`, `IndexSnapshot`, and `score_document`/`rank_candidates`.
* **What This Engine Does NOT Own:** Relational user/team transactions (`E2`), OS process spawning/supervision (`E3`), HTTP sessions or YouTube API calls (`E4`).

#### C. Inputs, Outputs and State
* **Inputs:** Raw `.pdf`/`.docx`/`.pptx`/`.txt`/`.md` paths and metadata facets; JSON spool payloads; search message `{"type":"search","q":...,"filters":...,"top_k":5}`.
* **Outputs:** Spool term-frequency dicts; binary segment directories; `MANIFEST.json`; ranked `doc_id` + score groups (`R`, `M`, `P`, `E`).
* **State Owned:** Immutable disk segments (`data/index/segments/`), `wal.log`, and in-memory `IndexSnapshot` (`latest`, `readers`, per-category `N` & `avgdl`).

#### D. Core Technical Mechanism
| Mechanism / Algorithm | Why It Is Needed | Reqs Supported |
|---|---|---|
| Custom Regex Tokenizer + Stopwords + Aliases + Light Stemmer | Ensures `"ESP-32"` and `"esp32"` map to identical index/query keys. | `FR-02` |
| Packed `<IHHH` Binary Postings + Sorted `terms.jsonl` | Compact 10-byte records with byte-offset direct slicing (no SQLite FTS5). | `FR-05`, `FR-15` |
| Write-Ahead Log (`wal.log`) + Atomic `MANIFEST.json` Replace | Single-commit-point crash safety and newest-segment-wins K-way merge. | `FR-05`, `FR-06` |
| BM25F-lite (`3·title + 2·tags + 1·body`, `K1=1.2`, `B=0.75`, per-cat IDF) | Prevents long study notes from outranking short hardware listings unfairly. | `FR-03`, `FR-04` |

#### E. Dependencies, Failure Behaviour and KPI
| Interface / Dependency | Possible Failure / Boundary Case | Expected Handling / Recovery | KPI |
|---|---|---|---|
| Spool dir & disk index (`P3` -> `P4`) | Crash mid-segment write or empty corpus (`N=0`, `df=0`, `avgdl=0`) | Discard dirs lacking `segment.meta.json`; replay `wal.log`; return `0.0`/`1.0` safe score bounds | `0` lost commits in `test_crash_recovery.py` |
| `P4` -> `P5` Ranking connection | `P5` unreachable or times out (`2.0 s`) | `handle_search` returns unranked candidates with `status="partial"` | `100%` search uptime even if ranking restarts |

---

### ENGINE 02 — DESCRIPTION SHEET

| Field | Entry |
|---|---|
| **Engine ID** | `E2` |
| **Engine Name** | **Relational Data, Validation & Traceability Engine (`DataVault`)** |
| **Primary Student Owner — SRN** | `[Enter SRN]` |
| **Primary Student Owner — Name** | **Laviza Maniyar** |
| **Requirement Cluster(s) / IDs** | `C2` — `FR-07`, `FR-08`, `FR-09`, `FR-12`, `FR-15`, `NFR-02`, `NFR-03`, `NFR-09` |
| **Primary KPI** | `0` double-booked team role slots in concurrent race tests (`test_race_accept.py`); `100%` parameterized queries in repos; `100%` RTM traceability. |
| **Independent Testability** | Testable against temporary SQLite DBs without FastAPI or multiprocessing (`test_teams.py`, `test_race_accept.py`, `test_listings.py`, `test_jobs.py`, `test_events.py`). |
| **Owner's Individual Deliverables** | `datavault/schema.sql`, `datavault/db.py`, `datavault/repos/*`, `datavault/seed/*`, `datavault/baselines/*`, `manage.py` benchmark & RTM. |

#### A. Engine Purpose and Description
Serves as the relational source of truth for users, academic resources, marketplace listings, project teams, events, moderation reports, and the durable `index_jobs` ledger, ensuring strict ACID invariants and test traceability.

#### B. Technical Responsibility and Boundary
* **Primary Responsibility:** Relational schema, foreign-key/CHECK enforcement, WAL concurrency configuration, `BEGIN IMMEDIATE` critical transactions, display row hydration, seed datasets, and benchmarks.
* **What This Engine Owns:** `datavault/schema.sql` (14 tables), repository functions (`repos/`), seeders, and `full_scan` / `sqlite_like` benchmark baselines.
* **What This Engine Does NOT Own:** Inverted index disk files (`E1`), process supervision (`E3`), HTTP cookie rendering or YouTube HTTP calls (`E4`).

#### C. Inputs, Outputs and State
* **Inputs:** Validated entity parameters from `E4` routers, `doc_id` batches from `/api/search`, job status updates from `E3` workers.
* **Outputs:** Persisted SQLite records, conflict/integrity exceptions, hydrated UI display maps, CSV/PNG benchmark metrics.
* **State Owned:** `data/campus.db` (SQLite 3 WAL file + 14 normalized tables).

#### D. Core Technical Mechanism
| Mechanism / Algorithm | Why It Is Needed | Reqs Supported |
|---|---|---|
| SQLite WAL Mode + `PRAGMA foreign_keys = ON` + `busy_timeout=5000` | Supports concurrent readers across `P1–P6` without immediate lock failures. | `NFR-03` |
| `BEGIN IMMEDIATE` + `CHECK (filled <= slots)` in `accept_request` | Prevents two concurrent accepts from over-filling the final team slot. | `FR-09`, `NFR-02` |
| Durable `index_jobs` Ledger + `sha256 UNIQUE` Constraint | Bridges DB writes to background index segments and blocks exact duplicate uploads. | `FR-07`, `FR-12` |

#### E. Dependencies, Failure Behaviour and KPI
| Interface / Dependency | Possible Failure / Boundary Case | Expected Handling / Recovery | KPI |
|---|---|---|---|
| Called by `E4` routers & `E3` dispatcher | Concurrent last-slot accept or duplicate SHA-256 / pending request | `ROLLBACK` transaction cleanly; surface `IntegrityError`/`ValueError` -> HTTP `409` | `0` double-bookings in `test_race_accept.py` |
| Seed/Benchmark CLI (`manage.py`) | Empty DB or baseline query mismatch | Sanity check asserts Method A and C match before timing runs | Measured 1k/5k/20k curve exported cleanly |

---

### ENGINE 03 — DESCRIPTION SHEET

| Field | Entry |
|---|---|
| **Engine ID** | `E3` |
| **Engine Name** | **Multi-Process Orchestration & IPC Engine (`ProcessCore`)** |
| **Primary Student Owner — SRN** | `[Enter SRN]` |
| **Primary Student Owner — Name** | **Namrata Suryavanshi** |
| **Requirement Cluster(s) / IDs** | `C3` — `FR-11`, `FR-12`, `NFR-04`, `NFR-05`, `NFR-08` (supports `FR-01`, `FR-06`) |
| **Primary KPI** | `100%` of interrupted worker jobs retried cleanly (`attempts+1`); automatic respawn of killed child services with healthy heartbeats restored. |
| **Independent Testability** | Testable via `test_ipc.py`, `test_worker.py`, `test_c1.py`, `test_c2.py`, `test_c4.py`, and live `taskkill` kill-and-recover demo. |
| **Owner's Individual Deliverables** | `run_all.py`, `processcore/supervisor.py`, `ipc.py`, `heartbeat.py`, `worker.py`, `indexer_process.py`, `search_service.py`, `ranking_service.py` process loop. |

#### A. Engine Purpose and Description
Coordinates 7 cooperating Windows `spawn`-safe OS processes (`P0–P6`), providing tailored IPC channels (private OS pipes, authenticated TCP request/reply connections, shared-memory heartbeats) and fault-tolerant auto-restart.

#### B. Technical Responsibility and Boundary
* **Primary Responsibility:** Dependency-ordered process startup, dispatcher job routing, shared-memory liveness polling, crash detection with backoff restart, and single-writer index lock isolation.
* **What This Engine Owns:** `supervisor.py`, IPC socket authkey framing (`ipc.py`), `heartbeat.py`, worker job loop (`worker.py`), and service entry points (`search_main`, `ranking_main`, `indexer_main`).
* **What This Engine Does NOT Own:** Mathematical BM25F scoring logic (`E1`), SQL schema design (`E2`), HTTP template/session handling (`E4`).

#### C. Inputs, Outputs and State
* **Inputs:** Child process targets, `config.IPC_SECRET`, queued `index_jobs`, IPC requests on `127.0.0.1:6100–6102`.
* **Outputs:** Health telemetry (`/health`), dispatched pipe jobs, socket replies, respawned processes on exit.
* **State Owned:** Shared-memory `multiprocessing.Array` heartbeats, child PID registry, restart backoff counters.

#### D. Core Technical Mechanism
| Mechanism / Algorithm | Why It Is Needed | Reqs Supported |
|---|---|---|
| Three Tailored IPC Primitives (Pipes, Authkey Sockets, Shared Memory) | Separates high-throughput job dispatch, request/reply search, and lock-free heartbeats. | `FR-11`, `NFR-08` |
| Shared-Memory Heartbeats + Crash-Loop Backoff | Detects hung/killed children within seconds and restarts without human intervention. | `FR-11`, `NFR-05` |
| Single-Writer Process (`P3`) + Lock-Free Reader (`P4`) | Eliminates multi-writer segment corruption and reader-writer deadlocks completely. | `FR-06`, `NFR-05` |

#### E. Dependencies, Failure Behaviour and KPI
| Interface / Dependency | Possible Failure / Boundary Case | Expected Handling / Recovery | KPI |
|---|---|---|---|
| `P2` Worker Pipe | Worker killed mid-extraction (`DBG`/crash) | Supervisor detects dead PID, marks `processing` job back to `pending`, spawns replacement worker | `100%` job completion after worker crash (`test_c2.py`) |
| `P4`/`P5` IPC Sockets | Client disconnects or `P4` restarts (`[WinError 10054]`) | Outer `listener.accept()` loop waits cleanly; `P1` invalidates & reconnects once | Seamless recovery across restarts |

---

### ENGINE 04 — DESCRIPTION SHEET

| Field | Entry |
|---|---|
| **Engine ID** | `E4` |
| **Engine Name** | **Web Interface, Auth & External Integration Engine (`WebVerse`)** |
| **Primary Student Owner — SRN** | `[Enter SRN]` |
| **Primary Student Owner — Name** | **Aryan Sunil Patil** |
| **Requirement Cluster(s) / IDs** | `C4` — `FR-01`, `FR-10`, `FR-13`, `FR-14`, `NFR-06`, `NFR-07`, `NFR-10` |
| **Primary KPI** | `100%` unauthorized/non-owner calls blocked (`401`/`403`); `0` internal search impact when YouTube API fails/times out; live Swagger `/docs`. |
| **Independent Testability** | Testable via FastAPI `TestClient` with stubbed IPC (`test_api_search.py`, `test_listing_and_project_ui.py`, `test_admin_system_status.py`) and `test_external_process.py`. |
| **Owner's Individual Deliverables** | `webverse/app.py`, `webverse/routers/*`, `webverse/templates/*`, `webverse/external/external_process.py`, `config.py`, `.env.example`. |

#### A. Engine Purpose and Description
Provides the public and authenticated browser/REST interface, session-based role & ownership security, upload gateway, Student Dashboard, Admin Console, and the isolated YouTube Data API v3 recommendation service (`P6`).

#### B. Technical Responsibility and Boundary
* **Primary Responsibility:** HTTP routing, Jinja2 rendering, `bcrypt`/cookie authentication, multipart upload limits & magic-byte invocation, IPC client locking, and isolated `P6` external search.
* **What This Engine Owns:** `webverse/app.py`, 6 domain routers, 17 HTML templates, and `external_process.py` (skip rules, 24h `web_cache`, circuit breaker).
* **What This Engine Does NOT Own:** Binary segment serialization (`E1`), database schema internals (`E2`), OS process spawning/supervision (`E3`).

#### C. Inputs, Outputs and State
* **Inputs:** HTTP requests, form/multipart bodies, session cookies, `.env` secrets (`CAMPUSCONNECT_SECRET`, `YOUTUBE_API_KEY`), IPC search/web replies.
* **Outputs:** HTML pages, JSON API payloads (`27` endpoints + `/health`), `401`/`403`/`409`/`422`/`503` errors, fallback YouTube links.
* **State Owned:** Signed cookie payloads, module-level `_search_lock`/`_external_lock`, `P6` circuit breaker state (`_failures`, `_quota_exhausted`).

#### D. Core Technical Mechanism
| Mechanism / Algorithm | Why It Is Needed | Reqs Supported |
|---|---|---|
| Starlette `SessionMiddleware` + `bcrypt` (`12` rounds) + Role/Owner Guards | Secures user logins and restricts mutations strictly to verified owners/admins. | `FR-10`, `NFR-06` |
| Upload Gate (`validate_upload` + `read(MAX+1)` + UUID path) | Stops oversized files, spoofed executables, and path-traversal attacks at HTTP entry. | `FR-07`, `NFR-03` |
| Isolated `P6` + 2s Timeout + 24h Cache + 3-Failure Circuit Breaker | Enriches search with YouTube tutorials while protecting internal search & daily quota. | `FR-13`, `NFR-07` |

#### E. Dependencies, Failure Behaviour and KPI
| Interface / Dependency | Possible Failure / Boundary Case | Expected Handling / Recovery | KPI |
|---|---|---|---|
| `P1` -> `P4` IPC client | `P4` restarting or socket reset | `_invalidate_search_conn()` closes handle, retries once, or emits clean `503` JSON | Zero hung browser requests |
| `P6` -> YouTube Data API v3 | Network timeout (`> 2s`) or `403 quotaExceeded` | Trip circuit breaker (`300s` / end-of-day); return stale cache or YouTube search link | `0 ms` delay added to `/api/search` |
