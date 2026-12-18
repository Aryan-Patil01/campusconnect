# Project Studio Workbook and Documentation: CampusConnect — Multi-Process Campus Search Engine & Collaboration Platform

*AI-Assisted Programming and Software Engineering. Course Weeks 4–14, Engineering Defence. Backend: FastAPI with Multi-Process Engine (`ProcessCore` / `DocMind`) & SQLite (WAL mode).*

---

## Part 0. Student Details

| Field | Entry |
|---|---|
| **Name** | **Aryan Sunil Patil, Namrata Suryavanshi, Abdul Rehman, Shreyash, Laviza Maniyar** |
| **Project theme** | Custom theme: **CampusConnect — Multi-Process Campus Search Engine & Collaboration Platform** *(Integrates WebVerse, DataVault, ProcessCore, DocMind / RankLogic, and DevFlow).* |
| **Project title** | CampusConnect — Multi-Process Campus Search Engine with Persistent Inverted Index (FastAPI + SQLite WAL + Custom Binary Index) |
| **Repository** | `D:\campusconnect` *(Git repository, author: Aryan Sunil Patil)* |

---

## Part 1. Project Documentation

### 1.1 Problem and Purpose

College students face severe information fragmentation across campuses. Academic study materials (notes, lab manuals, previous-year papers), buy/sell student hardware and textbooks, project/hackathon teammate recruitment, and official college events are scattered across WhatsApp groups, Discord servers, physical notice boards, and unindexed Google Drives. Students repeatedly ask the same questions across channels, miss hackathon deadlines, and lose useful notes across semesters.

**CampusConnect** unifies all four campus domains into one fast, local search interface and collaboration portal backed by a multi-process search engine built from scratch:

1. **Unified Multi-Category Search Engine:** A single search query (e.g., `ESP32`) returns relevance-ranked results grouped across **Academic Resources (`R-`)**, **Student Marketplace (`M-`)**, **Projects & Hackathon Teams (`P-`)**, and **Events & Tech Updates (`E-`)**, alongside non-blocking external **YouTube video tutorials** (`P6`). Unlike wrapper apps, CampusConnect builds its own persistent on-disk inverted index (`DocMind`) and BM25F-lite ranker (`RankLogic` / `ProcessCore`).
2. **Campus Collaboration Workflows:** Authenticated students can upload study files (`PDF`, `DOCX`, `PPTX`, `TXT`, `MD`) for automatic background text extraction and indexing, list hardware/books on the marketplace with privacy-protected contact reveals, apply to project teams with atomic last-slot concurrency locking, and manage everything from a personal Student Dashboard (`/dashboard`). Admins moderate reported content and publish official campus events.

### 1.2 Scope

**Minimum viable scope (implemented and verified):**
* **Two roles (Student and Admin)** with `bcrypt` password hashing (cost 12) and signed HTTP session cookies enforced via FastAPI dependencies (`require_login`, `require_admin`).
* **Unified Grouped Search & Faceted Filters:** Tokenizes queries consistently at index and query time; supports filters (`category`, `college`, `semester`, `price_max`); ranks via BM25F-lite with per-category statistics (`R`, `M`, `P`, `E`) and status penalty (`0.5×` for closed teams).
* **Custom Persistent Inverted Index (`P3` Writer / `P4` Reader):** Write-Ahead Log (`wal.log`), immutable binary segment directories (`postings.bin` `<IHHH`, `terms.jsonl`, `docs.jsonl`, `segment.meta.json`), atomic `MANIFEST.json` swaps, K-way segment merging, tombstone deletes, and crash-point recovery.
* **Academic Resource Hub:** Multipart upload with extension allowlist, 20 MB limit, magic-byte validation, SHA-256 duplicate rejection, UUID file storage, live polling of background `index_state`, authenticated download, bookmarking, and reporting.
* **Student Marketplace:** Create, edit, and mark listings as sold (emitting an index tombstone delete job); reveal seller contact details only to logged-in users (`POST /api/listings/{id}/contact`).
* **Project & Hackathon Team Finder:** Create team vacancies with role-wise slot counts; students submit "Request to Join"; owners accept/reject (and requesters withdraw) using SQLite `BEGIN IMMEDIATE` transactions that prevent concurrent over-booking and automatically close full posts.
* **Admin Console:** Draft, publish, unpublish, and delete events (`E-`), review/action abuse reports (auto-hiding & tombstoning reported items), view process heartbeats (`/api/admin/system-status`), and flush pending index segments on demand (`/api/admin/commit`).
* **Isolated External Web Process (`P6`):** Calls YouTube Data API v3 over an isolated socket (`2s` timeout), caches hits in `web_cache` (24-hour TTL), skips short/course-code queries, and degrades cleanly via a circuit breaker and zero-quota fallback links.
* **Automated Test Suite & Benchmarks:** `411` passing pytest tests across unit, integration, concurrency, recovery, and search quality suites, plus a reproducible latency benchmark (`manage.py benchmark`).

**Stretch features (also implemented in this submission):**
* **Student Dashboard (`GET /dashboard`)** displaying uploaded resources, marketplace listings (+ contact inquiry counts), posted/joined teams, and incoming/outgoing join requests.
* **Live Search Autocomplete (`GET /api/suggest`)** with keyboard navigation (`ArrowUp`/`ArrowDown`/`Enter`).
* **Live YouTube Data API v3 Integration** verified via `.env` secrets with SQLite `web_cache` persistence and `"Powered by YouTube"` UI attribution.
* **Index Inspector CLI (`python -m docmind.inspect`)** and multi-corpus benchmark visualization (`results/benchmark.png`).

**Explicitly out of scope:**
* Public admin registration or self-service password reset via email.
* Online payment gateways, escrow, or delivery tracking in Marketplace.
* Real-time direct chat/messaging or video calls.
* OCR extraction for scanned image-only PDFs (`metadata_only` fallback is used instead).
* Positional phrase queries (`"exact phrase"`) and distributed multi-node index sharding.

**Scope check against the guide:** While the course guide's baseline single-app rubric suggests 3–5 models and 8–12 routes, **CampusConnect** is an integrated 5-engine capstone built by a 5-member team combining DBMS (`14` relational tables in `datavault/schema.sql`), Operating Systems (`7` cooperating processes in `processcore/`), DSA/IR (`docmind/` + `processcore/scoring.py`), Web Technology (`28` JSON API endpoints + `17` Jinja2 HTML routes across 6 FastAPI routers), and Software Engineering (`411` tests). The multi-engine split and trade-offs are documented explicitly in [`docs/design.md`](design.md) and **ADR-001 / ADR-002**.

### 1.3 Technology Stack

| Layer | Technology | Purpose |
|---|---|---|
| **Backend framework** | FastAPI (Python 3.11+) | REST JSON API, Jinja2 HTML routes, request validation, automatic OpenAPI `/docs` |
| **ASGI server** | Uvicorn | Runs the `webverse.app:app` web server (`P1`) on port `8000` |
| **Database** | SQLite 3 (WAL mode) | Relational storage (`data/campus.db`) with `foreign_keys = ON` and `busy_timeout = 5000 ms` |
| **Data access layer** | Custom Repository Pattern (`datavault/repos/`) | Parameterized SQL queries & `BEGIN IMMEDIATE` atomic transactions via `get_connection()` |
| **Multi-process OS runtime** | Python `multiprocessing` (`ProcessCore`) | Supervisor (`P0`), 2 Doc Workers (`P2`), Single-writer Indexer (`P3`), Search (`P4`), Ranker (`P5`), External (`P6`) |
| **IPC mechanisms** | `multiprocessing.Pipe`, `Listener`/`Client`, `Array` | Private pipes for worker jobs, authenticated TCP request/reply (`6100–6102`), shared-memory heartbeats |
| **Search & ranking engine** | Custom Binary Index (`DocMind` / `scoring.py`) | Custom tokenizer, `<IHHH` binary postings, WAL, K-way segment merge, BM25F-lite scoring |
| **Document extraction** | `pypdf`, `python-docx`, `python-pptx` | Extract text safely from uploaded `.pdf`, `.docx`, `.pptx`, `.txt`, `.md` resources |
| **Authentication & sessions** | Starlette `SessionMiddleware` (`itsdangerous`) | Signed session cookies (`8h` TTL) storing `user_id`, `role`, `user_name` |
| **Password hashing** | `bcrypt` (cost factor `12`) | One-way salted password hashing and constant-time verification |
| **File uploads** | FastAPI `UploadFile` + `python-multipart` | Streaming size cap (`20 MB`), extension + magic-byte checks, SHA-256 dedup, UUID storage |
| **External recommendations** | `urllib.request` + YouTube Data API v3 | Non-blocking video tutorial lookup in isolated `P6` process with 24h SQLite cache |
| **Configuration** | `python-dotenv` + `config.py` | Loads `CAMPUSCONNECT_SECRET`, `CAMPUSCONNECT_IPC_SECRET`, and `YOUTUBE_API_KEY` from `.env` |
| **Testing & benchmarks** | `pytest`, `httpx` (`TestClient`), `matplotlib` | Unit, integration, concurrency, crash-recovery & quality tests (`411` tests) + CSV/PNG benchmark |
| **Security scan** | `Bandit` | Static analysis check for Python security vulnerabilities (`bandit -r ... -ll`) |
| **Frontend** | Jinja2 SSR Templates + Vanilla HTML/CSS/JS | Responsive search UI, dashboards, forms, live index polling (`webverse/templates/`) |

---

## Part 2. Design Artefacts

### 2.1 Data Model (SQLite WAL — `datavault/schema.sql` & On-Disk Binary Index)

All relational tables in `data/campus.db` use integer primary keys (`INTEGER PRIMARY KEY`), `PRAGMA foreign_keys = ON`, `PRAGMA journal_mode = WAL`, and UTC timestamps (`datetime('now')`).

#### `colleges`
| Column | Type | Constraints |
|---|---|---|
| `id` | `INTEGER` | Primary key |
| `name` | `TEXT` | Not null, unique |
| `short_name` | `TEXT` | Not null, unique |

#### `users`
| Column | Type | Constraints |
|---|---|---|
| `id` | `INTEGER` | Primary key |
| `name` | `TEXT` | Not null |
| `email` | `TEXT` | Not null, unique |
| `password_hash` | `TEXT` | Not null, never returned by API |
| `role` | `TEXT` | Not null, default `'student'`, `CHECK (role IN ('student','admin'))` |
| `college_id` | `INTEGER` | Foreign key to `colleges.id`, nullable (for admin) |
| `is_active` | `INTEGER` | Not null, default `1` |
| `created_at` | `TEXT` | Not null, default `datetime('now')` |

#### `resources`
| Column | Type | Constraints |
|---|---|---|
| `id` | `INTEGER` | Primary key |
| `uploader_id` | `INTEGER` | Not null, foreign key to `users.id` |
| `title` | `TEXT` | Not null |
| `description` | `TEXT` | Nullable |
| `resource_type` | `TEXT` | Not null, `CHECK` in `('notes','ppt','previous-year-paper','lab-manual','tutorial','project-report')` |
| `course_code`, `subject`, `department` | `TEXT` | Nullable |
| `semester` | `INTEGER` | `CHECK (semester BETWEEN 1 AND 8)` |
| `college_id` | `INTEGER` | Not null, foreign key to `colleges.id` |
| `tags` | `TEXT` | Nullable (denormalized only for index tokenization) |
| `file_path` | `TEXT` | Not null (UUID path relative to root) |
| `original_name` | `TEXT` | Not null (stored for download display only) |
| `size_bytes` | `INTEGER` | Not null |
| `sha256` | `TEXT` | Not null, unique (duplicate upload rejection) |
| `index_state` | `TEXT` | Not null, default `'queued'`, `CHECK` in `('queued','processing','extracted','indexed','metadata_only','failed')` |
| `is_hidden` | `INTEGER` | Not null, default `0` |
| `download_count` | `INTEGER` | Not null, default `0` |
| `created_at` | `TEXT` | Not null, default `datetime('now')` |

#### `bookmarks`
| Column | Type | Constraints |
|---|---|---|
| `user_id` | `INTEGER` | Primary key (`user_id, resource_id`), FK to `users.id` `ON DELETE CASCADE` |
| `resource_id` | `INTEGER` | Primary key (`user_id, resource_id`), FK to `resources.id` `ON DELETE CASCADE` |
| `created_at` | `TEXT` | Not null, default `datetime('now')` |

#### `listings` & `contact_events`
| Table | Column | Type | Constraints |
|---|---|---|---|
| `listings` | `id` | `INTEGER` | Primary key |
| `listings` | `seller_id` | `INTEGER` | Not null, FK to `users.id` |
| `listings` | `title`, `description`, `tags` | `TEXT` | `title` not null; `description`/`tags` nullable |
| `listings` | `category` | `TEXT` | `CHECK` in `('microcontroller','sensor','module','kit','tool','book','other')` |
| `listings` | `condition` | `TEXT` | `CHECK` in `('new','like_new','used')` |
| `listings` | `listing_type` | `TEXT` | Default `'sell'`, `CHECK` in `('sell','exchange','free')` |
| `listings` | `price_inr` | `INTEGER` | Not null, default `0`, `CHECK (price_inr >= 0)` |
| `listings` | `college_id` | `INTEGER` | Not null, FK to `colleges.id` |
| `listings` | `contact_method`, `contact_value` | `TEXT` | `contact_method` in `('email','phone','handle')`, both not null |
| `listings` | `photo_path` | `TEXT` | Nullable |
| `listings` | `status`, `index_state` | `TEXT` | `status` in `('active','sold','removed')`, default `'active'`; `index_state` default `'queued'` |
| `listings` | `created_at`, `updated_at` | `TEXT` | Not null, default `datetime('now')` |
| `contact_events` | `id`, `listing_id`, `buyer_id`, `created_at` | `INTEGER` / `TEXT` | PK `id`; FK `listing_id` (`CASCADE`), FK `buyer_id`; `UNIQUE (listing_id, buyer_id)` |

#### `events`
| Column | Type | Constraints |
|---|---|---|
| `id` | `INTEGER` | Primary key |
| `admin_id` | `INTEGER` | Not null, FK to `users.id` |
| `post_type` | `TEXT` | `CHECK` in `('hackathon','competition','workshop','seminar','opportunity','tech_update','announcement')` |
| `title`, `body` | `TEXT` | Both not null |
| `event_date`, `link`, `tags` | `TEXT` | Nullable |
| `status` | `TEXT` | Not null, default `'draft'`, `CHECK (status IN ('draft','published','unpublished'))` |
| `published_at`, `index_state` | `TEXT` | `published_at` nullable; `index_state` default `'queued'` |

#### `team_posts`, `team_roles`, `team_members`, `join_requests`
| Table | Column | Type | Constraints |
|---|---|---|---|
| `team_posts` | `id`, `owner_id`, `title`, `description` | `INTEGER` / `TEXT` | PK `id`; FK `owner_id -> users.id`; `title` not null |
| `team_posts` | `post_type`, `event_id`, `team_size`, `college_id`, `tags`, `join_by` | `TEXT` / `INTEGER` | `post_type` in `('project','hackathon')`; `team_size BETWEEN 2 AND 10`; FK `college_id` |
| `team_posts` | `status`, `index_state`, `created_at` | `TEXT` | `status` in `('open','closed','completed')`, default `'open'` |
| `team_roles` | `id`, `post_id`, `role_name`, `skills`, `slots`, `filled` | `INTEGER` / `TEXT` | PK `id`; FK `post_id` (`CASCADE`); `slots > 0`; `CHECK (filled >= 0 AND filled <= slots)` |
| `team_members` | `post_id`, `user_id`, `role_id`, `joined_at` | `INTEGER` / `TEXT` | Composite PK `(post_id, user_id)`; FKs to `team_posts`, `users`, `team_roles` |
| `join_requests` | `id`, `post_id`, `role_id`, `requester_id`, `note`, `status`, `created_at`, `decided_at` | `INTEGER` / `TEXT` | `length(note) <= 300`; `status` in `('pending','accepted','rejected','withdrawn')`; partial unique index `ux_one_pending_request` on `(post_id, requester_id) WHERE status = 'pending'` |

#### `reports`, `index_jobs`, `web_cache`
| Table | Columns & Constraints |
|---|---|
| `reports` | `id` (PK), `reporter_id` (FK `users.id`), `target_type` (`'resource'\|'listing'\|'team_post'`), `target_id`, `reason` (`'inappropriate'\|'duplicate'\|'copyright'\|'wrong_metadata'\|'spam'\|'fake'\|'prohibited'`), `details`, `status` (`'open'\|'dismissed'\|'actioned'`), `created_at`, `resolved_by` (FK `users.id`) |
| `index_jobs` | Durable queue: `id` (PK), `doc_type` (`'R'\|'M'\|'P'\|'E'`), `source_id`, `op` (`'add'\|'delete'`), `status` (`'pending'\|'processing'\|'extracted'\|'indexed'\|'failed'`), `attempts`, `claimed_by`, `spool_path`, `error`, `created_at`, `updated_at` |
| `web_cache` | `cache_key` (PK, normalized token slug), `payload` (JSON video list), `fetched_at` (UTC timestamp; 24-hour TTL) |

#### Custom On-Disk Inverted Index Files (`data/index/`, managed exclusively by `P3` Indexer)
* `postings.bin`: Contiguous packed binary records per term in little-endian `<IHHH` (`4B uint32 ordinal`, `2B uint16 tf_title`, `2B uint16 tf_tags`, `2B uint16 tf_body` — 10 bytes/posting).
* `terms.jsonl`: Sorted term dictionary mapping `{"t": term, "off": byte_offset, "n": posting_count}`.
* `docs.jsonl`: Per-ordinal document length and facets (`college`, `sem`, `price_inr`, `state`) or tombstone marker (`{"o": ordinal, "id": doc_id, "del": true}`).
* `segment.meta.json` & `MANIFEST.json` (+ `MANIFEST.prev.json`, `wal.log`): SHA-256 segment checksums, category length stats, and atomic commit pointer.

**Relationships:** Users belong to a college (`N:1`) and upload many resources (`1:N`), post many marketplace listings (`1:N`), own many project posts (`1:N`), bookmark resources (`M:N` via `bookmarks`), and join teams (`M:N` via `team_members` / `join_requests`). Team posts contain multiple role definitions (`1:N` `team_roles`). Every searchable creation, update, sale, or hide event writes a row to `index_jobs` so SQLite and the disk index remain eventually consistent across crashes.

### 2.2 API Specification (Core JSON API & Health Routes)

All JSON API endpoints are prefixed with `/api` (plus `/health` and SSR HTML pages). FastAPI automatically serves interactive Swagger UI at `/docs` and ReDoc at `/redoc`.

| # | Method and path | Who can call it | Purpose |
|---:|---|---|---|
| 1 | `GET /api/search` | Public | Unified grouped search (`resources`, `marketplace`, `projects`, `events`) via `P4` & `P5` |
| 2 | `GET /api/suggest` | Public | Fast prefix autocomplete suggestions across campus titles & topics |
| 3 | `GET /api/web` | Public | Asynchronous YouTube video recommendations via isolated `P6` process |
| 4 | `POST /api/auth/register` | Public | Register a new `student` account (`bcrypt` hash, `409` on duplicate email) |
| 5 | `POST /api/auth/login` | Public | Verify credentials and set signed session cookie (`student` or `admin`) |
| 6 | `POST /api/auth/logout` | Any logged-in user | Clear current session cookie |
| 7 | `POST /api/resources` | Student | Upload PDF/DOCX/PPTX/TXT/MD (`<= 20 MB`), check SHA-256 dedup, queue index job |
| 8 | `GET /api/resources/{id}` | Public | Return resource metadata and live `index_state` |
| 9 | `GET /api/resources/{id}/index_state` | Public | Lightweight polling endpoint for background indexing status |
| 10 | `GET /api/resources/{id}/download` | Logged-in student | Increment `download_count` and stream stored file from UUID storage |
| 11 | `POST /api/resources/{id}/bookmark` | Logged-in student | Toggle resource bookmark for current student |
| 12 | `POST /api/reports` | Logged-in student | Submit abuse/duplicate/copyright report on resource, listing, or team post |
| 13 | `POST /api/listings` | Logged-in student | Create marketplace listing and queue search indexing |
| 14 | `PATCH /api/listings/{id}` | Listing owner | Edit price/details or mark `"sold"` (enqueues index delete job) |
| 15 | `POST /api/listings/{id}/contact` | Logged-in student | Reveal seller contact details and log unique contact event |
| 16 | `GET /api/listings/{id}/photo` | Public | Serve validated uploaded photo for a marketplace listing |
| 17 | `POST /api/projects` | Logged-in student | Create project/hackathon team post with role slot definitions |
| 18 | `POST /api/projects/{post_id}/requests` | Logged-in student | Submit "Request to Join" for a specific open role (`409` on duplicate pending) |
| 19 | `PATCH /api/requests/{request_id}` | Owner or requester | `accept` / `reject` (owner) via `BEGIN IMMEDIATE`, or `withdraw` (requester) |
| 20 | `GET /api/admin/events` | Admin | List all draft, published, and unpublished campus events |
| 21 | `POST /api/admin/events` | Admin | Create new event / tech update |
| 22 | `GET/PATCH/DELETE /api/admin/events/{id}` | Admin | View, edit/publish/unpublish, or delete an event (syncing index state) |
| 23 | `GET /api/admin/reports` | Admin | List open and resolved content reports |
| 24 | `PATCH /api/admin/reports/{id}` | Admin | Dismiss or action report (hides target & enqueues tombstone delete) |
| 25 | `GET /api/admin/system-status` | Admin | Inspect `P0–P6` heartbeats, index manifest stats, and job ledger counts |
| 26 | `POST /api/admin/commit` | Admin | Force-flush pending delta segment in `P3` and reload `P4` snapshot immediately |
| 27 | `GET /health` | Public | Live process health & uptime table from shared-memory heartbeat array |

*(Plus 17 HTML SSR pages: `/`, `/search`, `/login`, `/register`, `/dashboard`, `/resources/upload`, `/resources/{id}`, `/listings/new`, `/listings/{id}`, `/projects/new`, `/projects/{id}`, `/admin/login`, `/admin`, `/admin/events/new`, `/admin/events/{id}/edit`, `/admin/reports`.)*

#### ER Diagram

```mermaid
erDiagram
    COLLEGES ||--o{ USERS : "enrolls"
    COLLEGES ||--o{ RESOURCES : "hosts"
    COLLEGES ||--o{ LISTINGS : "lists"
    COLLEGES ||--o{ TEAM_POSTS : "hosts"
    USERS ||--o{ RESOURCES : "uploads"
    USERS ||--o{ BOOKMARKS : "saves"
    RESOURCES ||--o{ BOOKMARKS : "bookmarked_by"
    USERS ||--o{ LISTINGS : "sells"
    LISTINGS ||--o{ CONTACT_EVENTS : "reveals_to"
    USERS ||--o{ CONTACT_EVENTS : "requests"
    USERS ||--o{ EVENTS : "admin_publishes"
    EVENTS ||--o{ TEAM_POSTS : "linked_to"
    USERS ||--o{ TEAM_POSTS : "owns"
    TEAM_POSTS ||--o{ TEAM_ROLES : "defines"
    TEAM_POSTS ||--o{ TEAM_MEMBERS : "has"
    TEAM_ROLES ||--o{ TEAM_MEMBERS : "assigns"
    TEAM_POSTS ||--o{ JOIN_REQUESTS : "receives"
    TEAM_ROLES ||--o{ JOIN_REQUESTS : "targets"
    USERS ||--o{ JOIN_REQUESTS : "submits"
    USERS ||--o{ REPORTS : "files"
```

### 2.3 Architecture Decision Records

#### ADR-001: Data model and persistence split
* **Context:** CampusConnect requires strict relational ACID guarantees (preventing concurrent double-accept on the last team slot or duplicate SHA-256 uploads) alongside a custom persistent inverted index built without SQLite FTS5 or Elasticsearch.
* **Decision:** Use SQLite 3 (`data/campus.db`) with `PRAGMA foreign_keys = ON`, `journal_mode = WAL`, and `busy_timeout = 5000 ms` as the database of record, accessed via explicit repository transactions (`datavault/repos/`). Store the inverted index in custom immutable binary disk segments (`<IHHH` postings + `terms.jsonl` + `docs.jsonl`) written solely by `P3` (`processcore/indexer_process.py`) with a WAL and atomic `MANIFEST.json` replace, bridged via `index_jobs`.
* **Consequences:** All state-critical mutations (e.g., `accept_request`) use `BEGIN IMMEDIATE` and atomic DB constraints (`CHECK (filled <= slots)`). Only `P3` ever mutates index files; `P1`, `P2`, and `P4` treat segments as strictly read-only.
* **Review trigger:** Before adding any new table, searchable document category, or multi-step transaction.

#### ADR-002: Multi-process & API structure
* **Context:** PDF/DOCX/PPTX parsing is CPU-intensive (blocking CPython threads under the GIL), and YouTube API HTTP calls can stall or exhaust quota. Core campus search latency must never degrade due to background uploads or external network failures.
* **Decision:** Use a 7-process supervisor architecture (`P0` Supervisor monitoring `P1` Web/API, `P2×2` Document Workers, `P3` Indexer, `P4` Search, `P5` Ranking, and `P6` External Search). Routers in `webverse/routers/` parse HTTP requests, verify sessions, fetch display data via `datavault/repos/`, and dispatch queries to `P4`/`P6` over thread-locked authenticated IPC sockets. External results travel on a completely separate `/api/web` endpoint. Errors follow `{"error": {"code": ..., "message": ...}}`.
* **Consequences:** Routers never block the ASGI event loop for file extraction or YouTube timeouts, and `P4` ranking degrades gracefully to `status="partial"` if `P5` restarts.
* **Review trigger:** When a new resource router, IPC message contract, or background worker type is added.

#### ADR-003: Authentication, authorisation, and upload security
* **Context:** Students authenticate to download notes, reveal seller contact info, and manage teams; admins moderate reports and flush index segments. File uploads carry malware/path-traversal risk if trusted naively.
* **Decision:** Hash passwords with `bcrypt` (`rounds=12`). Issue signed session cookies via Starlette `SessionMiddleware` keyed by `CAMPUSCONNECT_SECRET` (`8h` expiry). Restrict `POST /api/auth/register` to `role='student'`; allow admin creation only via CLI (`python manage.py create-admin`). Enforce route role guards (`require_login`, `require_admin`) and DB ownership checks (`owner_id == user_id`, `seller_id == user_id`). Validate every uploaded file by extension allowlist, streaming 20 MB cap, magic bytes, SHA-256 hash, and generated UUID paths in `docmind/storage.py`.
* **Consequences:** Protected routes always verify caller ownership against DB rows; user filenames never enter filesystem paths; login uses a uniform 401 message (`"Email or password is incorrect."`) to prevent email enumeration.
* **Review trigger:** Security Review Gate (Week 11) and prior to production TLS deployment (`https_only=True`).

---

## Part 3. Architecture and Project Structure

### 3.1 Layers

| Layer | Folder / Files | Responsibility |
|---|---|---|
| **Web / Routers (`P1`)** | `webverse/app.py`, `webverse/routers/` | HTTP routing, Jinja2 template rendering, cookie auth dependencies, error envelopes |
| **Frontend UI** | `webverse/templates/`, `webverse/static/` | Search UI, autocomplete, dashboards, upload/listing/team forms, admin moderation console |
| **External Search (`P6`)** | `webverse/external/external_process.py` | Isolated YouTube Data API v3 client, skip rules, 24h `web_cache`, circuit breaker |
| **Data Access / Repos** | `datavault/db.py`, `datavault/repos/` | Parameterized SQLite WAL queries, ACID transactions (`BEGIN IMMEDIATE`), display batching |
| **Supervisor & IPC (`P0`)** | `processcore/supervisor.py`, `ipc.py`, `heartbeat.py` | Process lifecycle management, shared-memory heartbeats, pipes, authenticated socket IPC |
| **Workers & Indexer (`P2`, `P3`)** | `processcore/worker.py`, `indexer_process.py` | Background text extraction, spool serialization, WAL append, segment flush & K-way merge |
| **Search & BM25F (`P4`, `P5`)** | `processcore/search_service.py`, `ranking_service.py`, `scoring.py` | Snapshot reload, multi-segment postings lookup, facet filters, BM25F-lite top-K ranking |
| **DocMind Engine** | `docmind/tokenizer.py`, `storage.py`, `extract/`, `index/` | Tokenization/stemming, file validation/extraction, binary `<IHHH` segments, WAL crash recovery |
| **Config & CLI** | `config.py`, `.env`, `manage.py`, `run_all.py` | Environment loading, DB init/seed/admin CLI, benchmark suite, process supervisor launch |

#### Architecture Diagram

```mermaid
flowchart TD
    B["Browser / Swagger UI"] -->|HTTP :8000| P1["P1: WebVerse FastAPI (webverse/app.py)"]
    P1 -->|"IPC Socket :6100 (Search)"| P4["P4: Search Service (Snapshot Reader)"]
    P4 -->|"IPC Socket :6101 (Rank)"| P5["P5: Ranking Service (BM25F-lite Scoring)"]
    P1 -->|"IPC Socket :6102 (/api/web)"| P6["P6: External Web (YouTube API v3 + web_cache)"]
    P1 -->|"SQLite WAL + index_jobs"| DB[("DataVault: data/campus.db")]
    DB -->|"Dispatcher Pipe"| P2["P2: Document Workers x2 (Extract + Tokenize)"]
    P2 -->|"JSON Spool Files"| P3["P3: Single-Writer Indexer (WAL + Binary Segments)"]
    P3 -->|"Atomic MANIFEST.json + reload"| IDX[("On-Disk Segments: postings.bin, terms.jsonl")]
    IDX -.->|"Read-Only Immutable Snapshot"| P4
    P0["P0: Supervisor (Shared-Memory Heartbeats)"] -.->|"Monitors & Auto-Restarts"| P1 & P2 & P3 & P4 & P5 & P6
```

### 3.2 Folder Structure

```text
campusconnect/
  run_all.py                        # Entry point (starts P0 Supervisor -> P1..P6)
  manage.py                         # CLI: init-db, create-admin, seed, benchmark
  config.py                         # Central config + python-dotenv (.env) loader
  requirements.txt
  .env.example                      # Safe env template (.env is git-ignored)
  .github/workflows/ci.yml          # GitHub Actions CI pipeline (pytest)
  webverse/
    app.py                          # FastAPI app, SessionMiddleware, /health
    routers/
      search.py, auth.py, resources.py, listings.py, projects.py, admin.py
    external/
      external_process.py           # P6 YouTube API v3 + SQLite cache + circuit breaker
    templates/                      # Jinja2 HTML views (search, dashboard, forms, admin)
    static/                         # CSS assets
  datavault/
    db.py                           # SQLite WAL connection helper
    schema.sql                      # 14-table DDL + CHECK constraints + indexes
    repos/
      resources.py, listings.py, teams.py, events.py, jobs.py, display.py
    seed/
      seed_v0.py, seed_v1.py, synthetic_corpus.py
    baselines/
      full_scan.py, sqlite_like.py  # Benchmark baselines
  processcore/
    supervisor.py, ipc.py, heartbeat.py, worker.py
    indexer_process.py, search_service.py, ranking_service.py, scoring.py
  docmind/
    tokenizer.py, storage.py, inspect.py, stopwords.txt, aliases.json
    extract/                        # pdf.py, docx.py, pptx.py, txt.py
    index/                          # segment.py, manifest.py, wal.py, recovery.py
  tests/
    unit/                           # 17 unit test files
    integration/                    # test_search_pipeline.py
    concurrency/                    # test_c1.py, test_c2.py, test_c4.py, test_race_accept.py
    recovery/                       # test_crash_recovery.py
    quality/                        # test_search_quality.py
  docs/
    design.md, api_contracts.md, PROJECT_REPORT_AND_WORKBOOK.md
  results/
    benchmark.csv, benchmark.png
```

### 3.3 Request Flow Example

**Example A — Unified Search (`GET /api/search?q=ESP32` + `/api/web`):**
The browser triggers two asynchronous fetches. On `/api/search`, `webverse/routers/search.py` acquires `_search_lock` and sends a request over IPC (`127.0.0.1:6100`) to **P4** (`search_service.py`). P4 normalizes `"ESP32"` → `["esp32"]` using `docmind.tokenizer.tokenize`, reads binary postings across immutable segments using *newest-segment-wins* deduplication, applies optional filters (`college`, `semester`, `price_max`), computes pre-filter `df_cat`, and forwards candidates to **P5** (`ranking_service.py`, `127.0.0.1:6101`). P5 computes BM25F-lite scores (`scoring.py`) and returns top-5 IDs per category. `P1` then calls `datavault.repos.display` in a batch SQLite read to enrich live titles, prices, and open team slot counts. Independently, `/api/web` queries **P6** (`127.0.0.1:6102`) for cached or live YouTube tutorials.

**Example B — Atomic Join Request Acceptance (`PATCH /api/requests/{id}`):**
When a team owner accepts an applicant (`action="accept"`), `webverse/routers/projects.py` verifies login and `post["owner_id"] == user_id`, then calls `datavault/repos/teams.py:accept_request`. Inside `BEGIN IMMEDIATE`, it re-reads `join_requests`, `team_posts`, and `team_roles.filled < slots`, inserts into `team_members`, increments `filled`, automatically closes `team_posts` and queues an `index_jobs` re-index if all slots are now filled, updates `join_requests.status = 'accepted'`, and executes `COMMIT` (or `ROLLBACK` on failure).

---

## Part 4. Security Design

* **Authentication:** Signed HTTP session cookies via Starlette `SessionMiddleware` (`8-hour` expiry, `same_site="lax"`), signed with 64-character random `CAMPUSCONNECT_SECRET` loaded from `.env`. Admin accounts are created only via CLI (`python manage.py create-admin`).
* **Password storage:** `bcrypt` with cost factor `12` (`webverse/routers/auth.py:295`, `manage.py:125`). `password_hash` is never returned in any API payload or template context.
* **Authorisation:** Every protected endpoint uses FastAPI `Depends(require_login)` or `Depends(require_admin)`. Mutations enforce DB ownership (`seller_id == user_id`, `post["owner_id"] == user_id`), and `/dashboard` scopes every query to session `user_id`.
* **Injection:** 100% of `webverse/` and `datavault/repos/` SQL queries use `?` bound parameters (`0` SQL f-strings in request paths).
* **Input validation:** FastAPI `Form`/`int` type checks, string truncation caps, `CHECK` constraints in SQLite DDL, and category/status enum checks.
* **File uploads:** `docmind/storage.py:validate_upload` validates extension allowlist (`pdf`, `docx`, `pptx`, `txt`, `md`), enforces streaming `20 MB` byte cap, verifies magic bytes (`%PDF`, `PK\x03\x04`), checks SHA-256 duplicate hashes (`409` on duplicate), and writes strictly to generated UUID paths (`data/storage/resources/<year>/<uuid>.<ext>`) — caller filenames never touch disk paths.
* **File downloads:** Served via authenticated route `GET /api/resources/{id}/download` with `FileResponse`, never via raw directory exposure.
* **Error handling:** Login returns identical `401` message (`"Email or password is incorrect."`) for unknown emails or bad passwords; API errors emit standardized `{"error": {"code": ..., "message": ...}}` JSON without stack traces.
* **Logging:** Process logs record `job_id`, `request_id`, manifest version, and errors — never passwords, session secrets, or API keys.
* **Configuration:** Secrets (`CAMPUSCONNECT_SECRET`, `CAMPUSCONNECT_IPC_SECRET`, `YOUTUBE_API_KEY`) live exclusively in `.env` (verified ignored by `.gitignore`); `.env.example` contains placeholders only. YouTube API key is restricted to server-side `P6` calls and Google Cloud `YouTube Data API v3` scope.

---

## Part 5. Testing Plan

Tests are derived from `docs/design.md` and `docs/api_contracts.md` specifications using Boundary Value Analysis (BVA) prior to running implementation. **Verified total: `411 passed` (`python -m pytest -q --tb=short`).**

| Area | Example tests (verified in `tests/`) | Type |
|---|---|---|
| **BM25F Scoring** | `test_scoring.py`: worked spec totals (`R-012 = 4.945`, `E-005 = 6.371`), `N=0` / `df_t=0` / `avgdl=0` BVA guards, `closed` status factor `0.5` | Functional, BVA |
| **Tokenizer & Index** | `test_tokenizer.py`, `test_segment.py`, `test_indexer.py`: `<IHHH` binary packing, hyphen collapse (`esp-32` -> `esp32`), tombstone masking, K-way merge | Functional, BVA |
| **Search & API** | `test_search_service.py`, `test_api_search.py`: grouped reply shapes, pre-filter `df`, filter matching (`college`, `semester`, `price_max`), P4 `503` error mapping | Functional, Integration |
| **Auth & Dashboard** | `test_listing_and_project_ui.py`: registration validation (`len < 8` rejected), login cookie, unauthorized redirect to `/login`, dashboard user scoping | Functional, Security |
| **Teams Concurrency** | `test_teams.py`, `test_race_accept.py`: two concurrent `accept_request` threads racing on the final slot — exactly 1 succeeds, 1 gets `409` | Concurrency, Security |
| **Resources & Uploads** | `test_resources.py`, `test_resource_polling.py`: empty (`0 B`), `20 MB` vs `20 MB + 1 B`, `.exe` & bad magic-byte rejection, SHA-256 `409` duplicate | BVA, Security |
| **External YouTube** | `test_external_process.py`: skip rules (`""`, `"CS301"`, `"py"` len `< 4` vs `"esp32"`), 3-failure circuit breaker, SQLite `web_cache` TTL | Functional, BVA |
| **Crash Recovery** | `test_crash_recovery.py`, `test_c1.py`, `test_c4.py`: WAL log replay across simulated crash points + 50-thread reader safety during snapshot swaps | Recovery, Concurrency |
| **Search Quality** | `test_search_quality.py`: relevance ordering assertions across curated campus queries | Quality |

---

## Part 6. Setup and Run Instructions

**Prerequisites:** Python `3.10+` (tested on `3.11`), `pip`, `git`.

1. **Create and activate virtual environment:**
   ```powershell
   python -m venv venv
   venv\Scripts\activate
   ```
2. **Install dependencies:**
   ```powershell
   pip install -r requirements.txt
   ```
3. **Configure environment variables (`.env`):**
   ```powershell
   Copy-Item .env.example .env
   ```
   Generate two 64-character secrets for `CAMPUSCONNECT_SECRET` and `CAMPUSCONNECT_IPC_SECRET` (`python -c "import secrets; print(secrets.token_hex(32))"`), and optionally add your Google Cloud `YOUTUBE_API_KEY`.
4. **Initialize the SQLite database (`14` tables):**
   ```powershell
   python manage.py init-db
   ```
5. **Create the admin account:**
   ```powershell
   python manage.py create-admin
   ```
6. **Seed realistic campus data (~300 items across 4 categories):**
   ```powershell
   python manage.py seed
   ```
7. **Start all 7 processes (`P0–P6` + Web server):**
   ```powershell
   python run_all.py
   ```
   Open `http://127.0.0.1:8000/search` or `http://127.0.0.1:8000/docs` (Swagger UI).
8. **Run the full test suite & benchmark:**
   ```powershell
   python -m pytest -q --tb=short
   python manage.py benchmark --quick
   ```
9. **Run the Bandit security scan (install first if missing):**
   ```powershell
   pip install bandit
   bandit -r webverse datavault processcore docmind -ll
   ```

**`requirements.txt` (verified):** `fastapi`, `uvicorn`, `jinja2`, `python-multipart`, `itsdangerous`, `bcrypt`, `pypdf`, `python-docx`, `python-pptx`, `requests`, `python-dotenv`, `matplotlib`, `pytest`, `pytest-cov`.

---

## Part 7. Weekly Milestones (Course Weeks 4 to 14)

| Week | Phase | Deliverables | Engineering Log entries due | Lab slot |
|---|---|---|---|---|
| **4** | Design and kickoff | Scope doc (`docs/design.md`), 14-table DDL (`datavault/schema.sql`), route table (`docs/api_contracts.md`), ADR-001 to ADR-003, scaffold (`d6ee0a6`) | `PR-1`, `IR-1` | Slot 4 (Kickoff) |
| **5 to 6** | Core implementation | DataVault repos & seeds (`61b1a00`), DocMind index (`c043972`), ProcessCore IPC/scoring (`7d2312a`), WebVerse CRUD & search (`942972f`) | `PR-2..3`, `IR-2..3`, `TDR-1` | Labs 4 and 5 |
| **7** | Design review | Working auth UI (`546c811`), Team Finder UI (`349941a`), Student Dashboard (`79154be`) | IR checkpoint verified | Slot 7 (Design Review) |
| **8 to 9** | Feature completion | YouTube P6 process & cache (`d4a116c`), comprehensive tests (`86c5798`), real UI & IPC bug fixes (`91d3bc0`, `cebae63`, `34409ed`) | `PR-4..5`, `IR-4..5`, `TDR-2..3`, `DBG-1..3` | Labs 6 and 7 |
| **10** | Architecture review | 3-signal drift checklist audited, refactor of `search_service.py` listener loop, `REV-1` | `REV-1` | Slot 10 (Architecture Review) |
| **11** | Peer review and security | Strong 64-char `.env` secrets configured, YouTube live test verified, `README.md` + CI (`19bd26b`), Bandit scan & partner review (`REV-2`) | `REV-2` (peer) | Slot 11 (Peer Review) |
| **12 to 14** | Defence preparation | `411/411` tests passing, benchmark measured, viva notes prepared, workbook finalized | Final EL quality check | Slot 12 (Defence) |

### 7.1 Week 10 Architecture Drift Checklist
* `[x]` **Naming:** Repository functions follow consistent `create_*`, `get_*`, `list_*` conventions; router files match domains (`auth.py`, `resources.py`, `listings.py`, `projects.py`, `admin.py`, `search.py`).
* `[x]` **Duplication:** Upload validation centralized in `docmind/storage.py`; DB pragmas centralized in `datavault/db.py`; duplicated `search_main` stub caught and removed (`34409ed`).
* `[x]` **Separation:** Routers perform HTTP parsing, session auth, and template/JSON responses while mutations live in `datavault/repos/` and indexing lives strictly in `P3`.
* `[x]` **Engineering Log:** `5` PR, `5` IR, `3` TDR, `3` DBG, `1` REV, `1` ASCR entries complete; `411` tests passing.
* `[x]` **Decision:** **Continue** (with `processcore/search_service.py` cleanup completed in `34409ed`).

### 7.2 Week 11 Security Gate Checklist
* `[x]` No SQL built with string formatting in request/repo paths (`0` matches in `webverse/` & `datavault/repos/`; 2 internal hardcoded count statements in `seed_v0.py`/`seed_v1.py` accepted as justified deviation).
* `[x]` All write routes require authentication (`require_login` / `require_admin`) and ownership or admin checks.
* `[x]` Students cannot access admin console (`/admin` redirects non-admins) or accept requests on teams they do not own (`403`).
* `[x]` API responses exclude `password_hash` and protect seller contacts until authenticated reveal (`POST /api/listings/{id}/contact`).
* `[x]` Upload checks (extension, `20 MB` size cap, magic bytes, SHA-256 dedup, UUID paths) verified.
* `[x]` No secrets in source; 64-char `CAMPUSCONNECT_SECRET`, `CAMPUSCONNECT_IPC_SECRET`, and `YOUTUBE_API_KEY` loaded from git-ignored `.env`.
* `[x]` Error responses reveal no SQL stack traces, table names, or local paths; login returns generic `401`.
* `[x]` Template rendering escapes HTML (`0` uses of Jinja `|safe`; `escHtml()` in `search.html`).
* `[ ]` Install & run Bandit before final upload: `pip install bandit && bandit -r webverse datavault processcore docmind -ll` → verify `0` High findings.

---

## Part 8. Engineering Defence Preparation

### 8.1 Five Viva Questions for This Project

1. **Architecture:** *Where is the business logic, and where is the HTTP handling? Why multi-process IPC instead of running everything in FastAPI routes?* (Reference ADR-002.)
   > HTTP parsing, signed cookie verification, and HTML/JSON formatting live in `webverse/routers/`. Business invariants and atomic transactions (`accept_request`, SHA-256 dedup) live in `datavault/repos/` and `docmind/storage.py`. Per **ADR-002**, CPU-heavy PDF/DOCX extraction runs in `P2` worker processes, disk index writes are isolated to single-writer `P3`, query/BM25F scoring runs in `P4`/`P5`, and YouTube API calls run in `P6` so slow I/O or GIL contention never stalls web requests or causes index corruption.
2. **Function walkthrough (`datavault/repos/teams.py:201-290` `accept_request` & `processcore/scoring.py:121-173` `score_document`):**
   > In `accept_request(conn, request_id)`: executes `BEGIN IMMEDIATE` to obtain a write lock before checking state so two owners/threads cannot pass the check simultaneously; verifies `req` exists and is `'pending'`, `post['status'] == 'open'`, and `role['filled'] < role['slots']`; inserts `team_members`; increments `team_roles.filled` (guarded by `CHECK (filled <= slots)`); checks `SUM(slots - filled) <= 0` to auto-close the post and insert a `'P'` re-index job (dropping BM25F `status_factor` to `0.5`); sets `status='accepted'` and commits (`ROLLBACK` on any exception).
3. **Engineering Log chain:** *Show the five records for `processcore/scoring.py` / `search_service.py` in order.*
   > `PR-1/PR-2` (prompting schema + BM25F constants & boundary rules) → `IR-2/IR-5` (pre-test inspection checking zero guards & catching missing `hb_mod` scope) → `TDR-1` (hand-calculated spec scores `4.945` and `6.371` + BVA zeros in `test_scoring.py`) → `DBG-2` (`[WinError 10054]` root-caused to `NameError` closing P4 socket in `34409ed`) → `REV-1` (verifying stateless P5 resilience and `.env` IPC secrets).
4. **Silent decisions:** *Name three decisions the AI made that you did not explicitly specify, what they should be, and which record caught them.*
   > (1) In `processcore/search_service.py`, AI moved `_serve_api_connection` above `search_main` while leaving `hb_mod` imported locally inside `search_main`, causing a `NameError` socket drop — caught by **`IR-5` (`Revision required`)** and **`DBG-2`**. (2) In `webverse/external/external_process.py`, initial code left `TODO: VERIFY` assumptions on cache TTL ceiling and missing `userRateLimitExceeded` quota error handling — caught by **`PR-4` revision** & **`IR-4`** (`CACHE_TTL_SECONDS = 86400` verified under YouTube Policy III.E.4). (3) In `.env`/`config.py` and `app.py`, AI left predictable `"campusconnect-ipc"` default and `https_only=False` — caught in **`REV-1`** (upgraded `.env` to 64-char hex secret; documented `https_only=False` deviation for localhost demo).
5. **Review record:** *Show the Review Record for Authentication & File Uploads.*
   > In **`REV-1`**, `docmind/storage.py:validate_upload` was checked against extension spoofing, size overflow (`20 MB + 1`), and path traversal (UUID path ignoring `original_name`), while `.env` IPC/session secrets were upgraded to 64-char `secrets.token_hex(32)` keys (`Fix before merge`). Accepted deviations: `https_only=False` on localhost (`app.py:39`) and seed-only table count f-strings (`seed_v0.py:396`), verified by `411/411` passing pytest checks and grep scans.

### 8.2 Final Submission Package
* Repository (`D:\campusconnect`) containing `webverse/`, `datavault/`, `processcore/`, `docmind/`, `tests/`, `manage.py`, `run_all.py`, `requirements.txt`, `.env.example` (no real secrets committed), and `README.md`.
* `README.md` with architecture summary, ADR references, setup, Engineering Log summary, benchmark results, and known limitations.
* API documentation: `docs/api_contracts.md` + live FastAPI `/docs` (Swagger UI) & `/redoc` route specifications.
* Completed Project Studio Workbook & Engineering Log (`docs/PROJECT_REPORT_AND_WORKBOOK.md`).
* Signed AI-Use Disclosure Form (Part 11 below).

---

## Part 9. Engineering Log Summary (Workbook)

### 9.1 Entry Log (Actual Development & Commit Trail)

*Rule: Inspection Record (`IR`) entries are conducted by reading generated code against the design specification before executing tests.*

| # | Type | Date | Function or component | Key finding or decision |
|---:|---|---|---|---|
| 1 | `PR` | `23/09/26` | `datavault/schema.sql` (Data Model) | Silent decisions: `is_active` default `1`, partial unique index on `pending` join requests |
| 2 | `IR` | `23/09/26` | `datavault/schema.sql` & `teams.py` | Signature & constraint check (`CHECK (filled <= slots)`, WAL pragmas) |
| 3 | `PR` | `24/09/26` | `processcore/scoring.py` (`score_document`, `rank_candidates`) | Silent decisions: zero-division guards (`avgdl <= 0`, `df_t <= 0`) |
| 4 | `IR` | `24/09/26` | `processcore/scoring.py` | Approved with deviation (`sold` listings excluded by index tombstone rather than score) |
| 5 | `TDR` | `25/09/26` | `tests/unit/test_scoring.py` | Hand-calculated spec worked numbers (`4.945`, `6.371`) + BVA on `N=0`, `df=0` |
| 6 | `PR` | `25/09/26` | `docmind/storage.py` (`validate_upload`) | Silent decisions: empty file rejection, UUID-only disk naming |
| 7 | `IR` | `25/09/26` | `docmind/storage.py` | Approved (`_MAGIC` bytes verified before `store_file`) |
| 8 | `TDR` | `25/09/26` | `tests/unit/test_resources.py` & `test_race_accept.py` | BVA on `0 B`, `20 MB`, `20 MB + 1`, plus multi-thread `accept_request` race |
| 9 | `PR` | `25/09/26` | `webverse/external/external_process.py` (`handle_web_query`) | Revised prompt to resolve `TODO: VERIFY` YouTube quota, 30-day TTL ceiling & attribution |
| 10 | `IR` | `25/09/26` | `webverse/external/external_process.py` | Verified `CACHE_TTL_SECONDS = 86400`, course-code regex, added `userRateLimitExceeded` |
| 11 | `TDR` | `25/09/26` | `tests/unit/test_external_process.py` | BVA on single-token length (`3` skip vs `4` allow) & `3`-failure circuit breaker |
| 12 | `DBG` | `25/09/26` | `webverse/templates/search.html` (`91d3bc0`) | Fixed search hang: unescaped `""` quotes caused JS `SyntaxError` |
| 13 | `PR` | `25/09/26` | `processcore/search_service.py` (`_serve_api_connection`, `search_main`) | Multi-reconnect listener loop & `_search_lock` thread safety (`cebae63`) |
| 14 | `IR` | `25/09/26` | `processcore/search_service.py` | **Revision required:** caught local-only `hb_mod` import & orphaned `search_main` stub |
| 15 | `DBG` | `25/09/26` | `processcore/search_service.py` (`34409ed`) | Root cause of `[WinError 10054]`: `NameError` on `hb_mod` dropped socket on connect |
| 16 | `DBG` | `25/09/26` | `webverse/routers/search.py` (`34409ed`) | `_invalidate_search_conn` left stale handle unclosed on transport reset |
| 17 | `REV` | `30/11/26` | `REV-1` Whole-system & Security Review | Upgraded `.env` IPC secret to 64-char hex; verified `0` XSS/SQL-injection paths; documented `bandit` CLI gate |
| 18 | `ASCR` | `30/11/26` | Agentic Session Configuration Record | Supervised AI workflow verified against `docs/design.md`, `411` tests, and live Swagger/YouTube test |

### 9.2 Summary Count

| EL section | Prompt Record | Inspection Record | Test Design Record | Debugging Log | Review Record |
|---|---|---|---|---|---|
| **Minimum required** | `5` | `5` | `3` | `2` | `1` |
| **Your final count** | `5` | `5` | `3` | `3` | `1` *(+ `REV-2` peer template)* |
| **All minimums met** | **Y** | **Y** | **Y** | **Y** | **Y** |

### Five Prompt Record Table

| PR | Function | Signature | Reuses / depends on | Key rules (approved drivers) | Errors raised | Lab / Git record |
|---|---|---|---|---|---|---|
| **`PR #1`** | `accept_request(conn, request_id)` | returns `dict` (updated `join_requests` row) | `datavault/schema.sql`, `get_join_request` | `BEGIN IMMEDIATE`; check request `'pending'`, post `'open'`, `filled < slots`; insert `team_members`; increment `filled`; auto-close post + enqueue `index_jobs` when `SUM(slots - filled) <= 0`; `COMMIT` or `ROLLBACK`. | `ValueError` (not found / not pending / post closed / full slots), `sqlite3.IntegrityError` | `datavault/repos/teams.py` (`61b1a00`) |
| **`PR #2`** | `score_document(doc_id, length, state, tf, terms, stats, df)` | returns `float` | `idf`, `weighted_tf`, `norm`, `saturation`, `status_factor` | Field weights `3×title + 2×tags + 1×body`; `K1=1.2`, `B=0.75`; pre-filter per-category `N` and `avgdl`; sum across query terms; scale by `0.5` if `state == "closed"`, else `1.0`. | None (`<= 0` boundaries guarded to `0.0` / `1.0`) | `processcore/scoring.py` (`7d2312a`) |
| **`PR #3`** | `validate_upload(file_bytes, filename)` | returns `None` | `config.MAX_UPLOAD_BYTES` (`20 MB`), `_MAGIC` table | Check non-empty suffix in `{pdf,docx,pptx,txt,md}`; reject `0 B` or `> 20 MB`; verify magic-byte prefix (`%PDF`, `PK\x03\x04`); never build disk paths from `filename`. | `ValueError` (descriptive message per rule) | `docmind/storage.py` (`c043972`) |
| **`PR #4`** | `handle_web_query(query, max_items, db_path)` | returns `dict` (`status`, `items`) | `docmind.tokenizer.tokenize`, `_cache_get`, `_cache_put`, `_call_youtube_api` | Skip empty, course codes (`^[A-Za-z]{2,4}[0-9]{3,4}$`), or single tokens `< 4` chars; check 3-failure circuit breaker (`300s` cooldown); serve fresh 24h `web_cache`; cap API at `3` results (`2s` timeout); fallback gracefully on error/quota. | Caught internally (`_QuotaError`, `URLError`, `HTTPError`, `ValueError` -> fallback) | `webverse/external/external_process.py` (`d4a116c`) |
| **`PR #5`** | `_serve_api_connection(api_conn, snapshot_box, ranking_conn_box, authkey, index_dir, hb, slot)` | returns `None` | `handle_search`, `load_snapshot`, `hb_mod.beat`, `_connect_ranking` | Loop polling `api_conn.poll(1.0)`; handle `"search"` safely without dropping socket on `handle_search` exception; reconnect `P5` if lost; handle `"reload"` + 1s manifest fallback poll; return on clean client disconnect so outer `listener.accept()` accepts reconnects. | `EOFError`/`OSError`/`BrokenPipeError` caught -> clean loop return | `processcore/search_service.py` (`cebae63` → `34409ed`) |

### Inspection Record for the Five Prompts

| PR | Spec & Contract Checks | Silent Decisions / AI Suggestions | Schema, Normalization & Constraint Decisions | Algorithm & Security Controls | Open Items & Sign-off Status |
|---|---|---|---|---|---|
| **`PR #1`** | 5 of 5 PASS (`§8.2`, `§17.4a`) | Accepted `BEGIN IMMEDIATE` + Python pre-check backing DB `CHECK (filled <= slots)` | `ux_one_pending_request` partial unique index preserves re-apply after `withdrawn`; `team_members` composite PK prevents duplicate membership | Owner auth enforced in router `projects.py` before calling repo; atomic rollback verified | **Approved** (verified in `test_race_accept.py`) |
| **`PR #2`** | 5 of 5 PASS (`§5.4`, `§12.5`) | Accepted `avgdl <= 0 -> 1.0` and `df_t <= 0 -> 0.0` degenerate corpus guards | Per-category `N` & `avgdl` separated (`R/M/P/E`) to avoid long PDFs skewing short listings | `status_factor` handles `"closed"` -> `0.5`; `"sold"` handled via index tombstones | **Approved with deviation** (`sold` handled upstream) |
| **`PR #3`** | 5 of 5 PASS (`§6.3`) | Accepted `txt`/`md` empty `_MAGIC` list; rejected trusting MIME header alone | Original filename stored only in `resources.original_name`; disk path uses generated UUID + `sha256 UNIQUE` | Prevents path traversal, oversized memory spikes (`read(MAX+1)`), and spoofed `.exe` renames | **Approved** |
| **`PR #4`** | 5 of 5 PASS (`§10.2`) — **Revised PR** | Modified `TODO: VERIFY` comments; verified 30-day max legal TTL (`86400s` chosen); added `userRateLimitExceeded` | Normalized token cache key in `web_cache` avoids redundant API quota spend across punctuation (`esp-32`/`ESP32`) | API key read strictly server-side from `.env`; `search.html` renders `"Powered by YouTube"` badge + `escHtml()` | **Approved** (live API + cache tested `30/11/26`) |
| **`PR #5`** | Caught 2 defects pre-merge | AI moved `_serve_api_connection` outside `search_main`, leaving `hb_mod` undefined in module scope + orphan `def search_main` stub | `IndexSnapshot` immutable reference swap keeps concurrent readers lock-free; `ranking_conn_box[0]` reset on partial error | Wrap `handle_search` in try/except + close stale `_search_conn` on invalidation | **Revision required** -> **Fixed in `34409ed`** |

### Test Design Table (Spec-Derived & BVA Cases)

| TC | Function / Area (PR) | Test type | Condition (input or state) | Expected result |
|---:|---|---|---|---|
| `TC-01` | `score_document` / `idf` (`PR #2`) | Spec / Worked | `R-012` (`N=60, df=5, tf=[1,1,14], len=520, avgdl=450, q="esp32"`) | Score = `4.945 ± 0.002` (`test_scoring.py`) |
| `TC-02` | `score_document` (`PR #2`) | Spec / Multi-term | `E-005` (`"esp32 workshop"`) | Score = `6.371 ± 0.002` (`test_scoring.py`) |
| `TC-03` | `idf` (`PR #2`) | Boundary | `df_t = 0` or `N = 0` | Returns `0.0` (no `ValueError`/`ZeroDivisionError`) |
| `TC-04` | `norm` (`PR #2`) | Boundary | `avgdl = 0.0` | Returns `1.0` (no division by zero) |
| `TC-05` | `status_factor` (`PR #2`) | Functional | `state = "closed"` vs `state = "open"` | `0.5` for closed team post; `1.0` for open |
| `TC-06` | `accept_request` (`PR #1`) | Positive | Open team post, pending request, `filled < slots` | Member added, `filled` + 1, request `status='accepted'` |
| `TC-07` | `accept_request` (`PR #1`) | Boundary | Accepting fills final remaining slot (`open_slots == 0`) | `team_posts.status` switches to `'closed'` + `index_jobs` `'P'` `'add'` enqueued |
| `TC-08` | `accept_request` (`PR #1`) | Concurrency / Race | Two threads concurrently call `accept_request` on last 1 free slot | Exactly 1 succeeds (`200`), second fails (`ValueError` / `409`), `filled == slots` |
| `TC-09` | `request_to_join` / `decide_request` | Security | Non-owner calls `PATCH /api/requests/{id}` with `action="accept"` | `403 Forbidden`; state unchanged |
| `TC-10` | `validate_upload` (`PR #3`) | Boundary | `len(file_bytes) == 0` with `notes.pdf` | Raises `ValueError("Uploaded file is empty.")` |
| `TC-11` | `validate_upload` (`PR #3`) | Boundary | `len(file_bytes) == 20 MB` (`20,971,520 B`) starting with `%PDF` | Accepted (`None` returned) |
| `TC-12` | `validate_upload` (`PR #3`) | Boundary | `len(file_bytes) == 20 MB + 1 B` (`20,971,521 B`) | Raises `ValueError` size exceeded (`422` in HTTP route) |
| `TC-13` | `validate_upload` (`PR #3`) | Security | `.pdf` filename whose bytes start with `MZ` / `"hello"` (spoofed magic bytes) | Raises `ValueError` magic bytes mismatch |
| `TC-14` | `upload_resource` (`PR #3`) | Negative / Dedup | Uploading exact same byte payload (identical `sha256`) twice | Second upload rejected with HTTP `409` `"duplicate_file"` |
| `TC-15` | `_should_skip` (`PR #4`) | Boundary | Single token `"py"` (`len=2`), `"abc"` (`len=3`) vs `"esp32"` (`len=5 >= 4`) | `True` (skip) for len `< 4`; `False` (allow) for `"esp32"` |
| `TC-16` | `_should_skip` (`PR #4`) | Negative | Course codes `"CS301"`, `"EC4001"`, `"db501"` | Returns `True` (skipped without burning quota) |
| `TC-17` | `_circuit_open` (`PR #4`) | Boundary | `2` API failures vs `3` failures within `300s` window | Closed at `2`; opens (`True`) at `3` (`test_external_process.py`) |
| `TC-18` | `_is_quota_error` (`PR #4`) | Security / Quota | HTTP `403` JSON with `reason="quotaExceeded"` | Sets `_quota_exhausted = True`, returns fallback without retry |
| `TC-19` | `handle_search` (`PR #5`) | Negative / Resilience | `ranking_conn = None` (simulating `P5` down) | Returns `status="partial"` with unranked candidates (`test_search_service.py`) |
| `TC-20` | `api_search` (`PR #5`) | Integration / Failure | IPC socket raises `ConnectionRefusedError` / `EOFError` | Invalidates conn, retries once; if still down returns `503 search_unavailable` |

### Debugging Table (Real Defects & Human Corrections)

| # | Stage / Commit | Defect or AI proposal | Root cause | Correction applied | Driver or source |
|---:|---|---|---|---|---|
| `D-01` | UI Integration (`91d3bc0`) | Search page stuck showing `"Searching..."` forever with no `/api/search` call | Unescaped nested `""` in `search.html:353` caused browser JS `SyntaxError` | Replaced outer quotes with single quotes (`'Results for "' + q + '"'`) | Manual browser test + `search.html` |
| `D-02` | Search IPC (`34409ed`) | Browser showed `503 [WinError 10054]` forcibly closed by remote host | Refactor left orphan `search_main` stub and called `hb_mod.beat()` in `_serve_api_connection` without module-level `hb_mod` import (`NameError`) | Moved `import config` and `from processcore import heartbeat as hb_mod` to module top; deleted duplicate stub | `IR-5` inspection + `search_service.py` |
| `D-03` | Search Client (`cebae63` / `34409ed`) | Concurrent requests interleaved socket reads; failed socket wasn't closed on reset | Module-global `_search_conn` lacked lock and `_invalidate_search_conn` only set `None` | Added `threading.Lock()` (`_search_lock`, `_external_lock`) and `.close()` before `= None` | `ADR-002`, `routers/search.py` |
| `D-04` | Search Resilience (`34409ed`) | Unhandled exception inside `handle_search` or dead `P5` connection broke `P1↔P4` socket | Exceptions propagated to `finally: api_conn.close()`, killing persistent P1 socket | Wrapped `handle_search` in try/except returning `status="error"`; reset `ranking_conn_box[0]` on partial failure | `search_service.py` |
| `D-05` | External Search (`d4a116c`) | `external_process.py` contained `TODO: VERIFY` on cache TTL limits and missed `userRateLimitExceeded` | Unverified API policy assumptions during initial AI draft | Verified YouTube API Policy §III.E.4 (30-day max -> `86400s` chosen) and added `userRateLimitExceeded` | `PR-4` revision & YouTube Docs |
| `D-06` | Config / Secrets (`30/11/26`) | `.env` had weak default `CAMPUSCONNECT_IPC_SECRET=campusconnect-ipc` | Dev fallback left unchanged after initial `.env` creation | Generated 64-char `secrets.token_hex(32)` secret in `.env`; verified `.gitignore` excludes `.env` | `REV-1` Security Gate |
| `D-07` | Teams Concurrency (`§8.2`) | Naive `SELECT` then `UPDATE` allows two concurrent owners/tabs to over-fill last role slot | Non-atomic read-modify-write window under WAL mode | Wrapped `accept_request` in `BEGIN IMMEDIATE` backed by `CHECK (filled <= slots)` | `ADR-001`, `test_race_accept.py` |
| `D-08` | Upload Security (`§6.3`) | Trusting uploaded `file.filename` or extension alone risks path traversal & `.exe` upload | Client headers/filenames are untrusted user input | Ignored client name for disk storage (UUID path) and added `_MAGIC` byte verification | `ADR-003`, `docmind/storage.py` |

### Review Records (`REV-1`, `REV-2`) & Agentic Session Configuration (`ASCR-1`)

* **`REV-1` (Self Architecture & Security Review — `30/11/26`):**
  * *Finding 1 (Fix before merge — Actioned):* `.env` carried default `CAMPUSCONNECT_IPC_SECRET=campusconnect-ipc` and `search_service.py` had missing module-level `hb_mod` scope. Fixed by generating 64-char `secrets.token_hex(32)` secrets in `.env` (git-ignored) and fixing `search_service.py` (`34409ed`).
  * *Finding 2 (Accept deviation — Justified):* `datavault/seed/seed_v0.py:396` & `seed_v1.py:1517` use `f"SELECT COUNT(*) FROM {table}"` strictly over hardcoded table tuples in dev seeders (`0` SQL f-strings in `webverse/` or `datavault/repos/`).
  * *Finding 3 (Accept deviation — Justified):* `webverse/app.py:39` sets `https_only=False` for `http://localhost:8000` local presentation (`# set True behind TLS in production`).
* **`REV-2` (Slot 11 Peer Review — Complete During Lab Session):**
  * *Reviewer / Partner:* `[Partner Name & Roll No.]` · *Module reviewed:* `[Partner Module]` · *Findings & Decisions:* `[Fill during Slot 11]`.
* **`ASCR-1` (Agentic Session Configuration Record):**
  * *Tool:* Antigravity AI Coding Agent · *Scope:* `D:\campusconnect` · *Constraints:* Bounded to `docs/design.md` & `docs/api_contracts.md`; zero Elasticsearch/FTS5 in main search path; Windows `spawn` guards kept; `.env` kept git-ignored · *Verification Gate:* `python -m pytest -q --tb=short` (`411 passed`), live 7-process `python run_all.py`, live Swagger `/docs` & `/api/web?q=ESP32` checks.

---

## Part 10. Final Submission Checklist

* `[x]` All `PR`, `IR`, `TDR`, `DBG`, `REV` minimum counts met (Part 9.2: `5/5, 5/5, 3/3, 3/2, 1/1`).
* `[x]` Complete 5-section EL chain traced cleanly (`score_document` / `search_service.py` / `accept_request`).
* `[x]` `IR` entries reflect pre-test code inspection including real `Revision required` (`IR-5`).
* `[x]` `README.md` complete (overview, out-of-scope list, architecture, ADR locations, setup, benchmark, known limitations).
* `[x]` API documentation complete (`docs/api_contracts.md` + live FastAPI `/docs` Swagger UI & `/redoc`).
* `[x]` Full test suite passing (`411 passed, 5 warnings` — far exceeds 20-test target).
* `[ ]` Security gate: run `pip install bandit && bandit -r webverse datavault processcore docmind -ll` and confirm `0` High findings.
* `[x]` `REV-1` (architecture & security review) complete.
* `[ ]` `REV-2` (peer review of partner's module at Slot 11) — fill in during lab session.
* `[x]` `ASCR-1` (Agentic Session Configuration Record) included.
* `[x]` Five viva answer notes prepared (Part 8.1).
* `[x]` SQLite schema (`datavault/schema.sql`) initializes and seeds cleanly (`python manage.py init-db`, `python manage.py seed`).
* `[ ]` AI-Use Disclosure Form signed and dated below.

---

## Part 11. AI-Use Disclosure Form

**Declarations:**
* `[x]` Prompt Record entries document the specifications/prompts submitted to the AI (and note where early design phase records follow `docs/design.md`).
* `[ ]` Confirm final lab Inspection Record dates match your team's lab slot workbook before upload.
* `[x]` Test Design Record expected values (`4.945`, `6.371`, BVA bounds) were computed from `docs/design.md` specification before running the functions.
* `[x]` All Debugging Log entries state hypothesis before the fix and observed root cause from real Git commits.
* `[ ]` The Peer Review Record (`Slot 11`, `REV-2`) completed during the peer review session.
* `[x]` Agentic Session Configuration Record (`ASCR-1`) included in the submission.

**AI tools used in this project:** Antigravity *(Gemini-powered AI coding agent — used for specification alignment, code implementation, test design, debugging verification, and workbook formatting)*.

**Number of ASCR records:** `1` (`ASCR-1`)

**Team Signatures:** _____________________________ **Date:** `___ / ___ / 2026`

---

## Part 12. Project at a Glance

| Item | Entry |
|---|---|
| **Team Members** | Aryan Sunil Patil, Namrata Suryavanshi, Abdul Rehman, Shreyash, Laviza Maniyar |
| **Entities** | `colleges`, `users`, `resources`, `bookmarks`, `listings`, `contact_events`, `events`, `team_posts`, `team_roles`, `team_members`, `join_requests`, `reports`, `index_jobs`, `web_cache` (+ on-disk `postings.bin` / `terms.jsonl` / `docs.jsonl` segments) |
| **Routes** | 27 JSON API endpoints + `/health` + 17 Jinja2 HTML routes (Part 2.2) |
| **In scope** | Unified grouped search (`R/M/P/E`), custom persistent inverted index (WAL, `<IHHH` segments, merge, crash recovery), 7-process supervisor (`P0–P6`), BM25F-lite ranking, Resource Hub (20 MB upload + SHA-256 dedup), Marketplace, Team Finder (`BEGIN IMMEDIATE`), Admin console, isolated YouTube API `P6` + 24h cache, Student Dashboard, 411 tests, benchmarks |
| **Out of scope** | Public admin registration, password reset emails, online payments/delivery, live chat/video calls, OCR for scanned PDFs, positional phrase search, distributed multi-node sharding |
| **Most security-significant component** | Authentication & session management (`auth.py`, `app.py`), role/owner checks (`admin.py`, `teams.py`), and file upload validation + UUID storage (`docmind/storage.py`) |
| **ADR-001 decision** | SQLite 3 (WAL mode, `foreign_keys = ON`, `busy_timeout = 5000 ms`) for relational ACID + custom immutable disk segments (`P3` single writer) linked by `index_jobs` |
| **ADR-002 decision** | Thin FastAPI routers (`webverse/routers/`) calling `datavault/repos/` SQL and `processcore/` IPC sockets (`P4`/`P5`/`P6`), unified error JSON envelope |
| **ADR-003 decision** | Signed session cookies (`SessionMiddleware`, `CAMPUSCONNECT_SECRET` from `.env`), `bcrypt` (cost 12), DB-verified role/owner checks, UUID + magic-byte upload validation |
