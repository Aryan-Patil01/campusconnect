# CHAPTER 5 — SPRINT 2 STUDENT HANDBOOK (Gate 3 / Review 4)

**CampusConnect — Multi-Process Search Engine & Collaboration Platform**  
> Team 04 (Gate 0 Ref: Team A3) | Guide: Miss Manasi S | Dept. of CSE | Repo: `https://github.com/Aryan-Patil01/campusconnect.git` (`main` @ `c665dc8`)

> **Action Needed:** Replace `[ENTER SRN]` in Section 5.1 with each student's official university SRN before uploading to Drive.

## 5.1 Team and Engine Register

| Field | Student Entry |
|---|---|
| Team number | Team 04 (Gate 0 Ref: Team A3) |
| Theme | Theme 2 — Multi-Process Search Engine with Persistent Index |
| Artefact | CampusConnect — Multi-Process Campus Search Engine & Collaboration Platform |
| Guide | Miss Manasi S |
| Department | Department of Computer Science and Engineering (KLE Technological University, Belagavi) |
| Repository URL | https://github.com/Aryan-Patil01/campusconnect.git  (Branch: main  \|  Baseline HEAD: c665dc8) |
| Date | 2026-12-18  (Sprint 2 / Review 4 — Gate 3) |

| Student | SRN / USN | Student Name | Engine / Responsibility |
|---|---|---|---|
| 1 | [ENTER SRN] | Vikas Betageri | E1 — DocMind / RankLogic (DSA & IR: extraction, tokenizer, binary segments, WAL, BM25F) |
| 2 | [ENTER SRN] | Laviza Maniyar | E2 — DataVault (DBMS: 14-table SQLite WAL schema, constraints, BEGIN IMMEDIATE locks, baselines) |
| 3 | [ENTER SRN] | Namrata Suryavanshi | E3 — ProcessCore (OS: P0 supervisor, P1–P6 lifecycle, duplex pipes, TCP IPC, heartbeats, recovery) |
| 4 | [ENTER SRN] | Aryan Sunil Patil | E4 — WebVerse (WT: 6 FastAPI routers, 16 SSR templates, bcrypt/RBAC, upload gate, P6 YouTube circuit breaker) |

| Engine ID | Approved Engine Name | Owner A–D | Main Function |
|---|---|---|---|
| E1 | DocMind / RankLogic (DSA & IR) | Vikas Betageri (Owner A) | Document extraction (PDF/DOCX/PPTX/TXT/MD), 7-step tokenizer, <IHHH> binary postings, WAL + MANIFEST, K-way merge & BM25F-lite ranking |
| E2 | DataVault (DBMS) | Laviza Maniyar (Owner B) | 14-table SQLite WAL schema, foreign-key/CHECK invariants, SHA-256 blob dedup, BEGIN IMMEDIATE last-slot lock, display batch hydration |
| E3 | ProcessCore (OS) | Namrata Suryavanshi (Owner C) | P0 supervisor watchdog, ordered spawn (P3→P4→P5→P2×2→P6→P1), private duplex pipes, TCP/JSON authkey IPC (6100–6102), crash respawn |
| E4 | WebVerse (Web Tech) | Aryan Sunil Patil (Owner D) | FastAPI REST/SSR layer (6 routers, 16 Jinja2 templates, 739L CSS), bcrypt/SessionMiddleware RBAC, magic-byte validation, P6 YouTube service |

## 1. Sprint 2 Plan and Backlog

| Task / FR ID | Engine / Owner | Work to Implement | Done When... | Status |
|---|---|---|---|---|
| FR-01, FR-02, FR-03 | E1 / E4 (Vikas, Aryan) | Build unified grouped search (R/M/P/E), shared tokenizer, prefix /api/suggest, pre-filter facet counts | ESP32 & esp-32 return identical grouped JSON & facet invariants pass | Done |
| FR-04, FR-05, FR-06 | E1 (Vikas Betageri) | Implement <IHHH> SegmentWriter/Reader, WAL replay, atomic MANIFEST swap, K-way merge & BM25F-lite scoring | Spec values 4.945 / 6.371 reproduced (±0.002) & 0 lost docs on WAL replay | Done |
| FR-07, FR-08, FR-09 | E2 / E4 (Laviza, Aryan) | Build 14-table SQLite WAL schema, 20 MB upload + SHA-256 dedup, market tombstones, BEGIN IMMEDIATE team lock | Duplicate SHA-256 blocked (409) & 0 over-booked last slots in thread race | Done |
| FR-10, FR-14 | E4 (Aryan Sunil Patil) | Implement bcrypt(12) signed sessions, RBAC (401/403), Student Dashboard, Admin Console & clean production UI | All 16 templates styled cleanly; unauthorized/student routes denied | Done |
| FR-11, FR-12 | E3 (Namrata Suryavanshi) | Implement P0 supervisor, shared-mem heartbeats, duplex worker pipes, TCP listeners & durable index_jobs retry | Killed worker/indexer respawns cleanly & requeues interrupted jobs | Done |
| FR-13, FR-15 | E4 / E1 / E2 (Aryan, Vikas, Laviza) | Build P6 YouTube process (2s timeout, 24h web_cache, 3-strike breaker) + 1k/5k/20k latency benchmark | P6 fails gracefully to fallback link & benchmark PNG/CSV exported cleanly | Done |

## 2. Sprint 1 Design Handoff

| Engine ID | Approved Design Reference | Implementation Dependency | Approved Notes / Deviations |
|---|---|---|---|
| E1 (DocMind / RankLogic) | docs/design.md §§5, 12.2–12.5; S1_Gate1_Requirements_and_Engine_Decomposition.md | Consumes spool JSON from E3 workers & serves E4 /api/search via P4/P5 IPC; hydrates IDs via E2 | Gate 0 PPT called engine 'RankLogic' (#02); Sprint 1 unified ID as E1 DocMind/RankLogic (code split across docmind/ & processcore/scoring.py). No silent API changes. |
| E2 (DataVault) | datavault/schema.sql (docs/design.md §8); api_contracts.md §17.4 | Provides connection factory & repos to E4 routers and index_jobs queue to E3 dispatcher | All 14 tables & BEGIN IMMEDIATE locking strictly match Gate 2 schema; added display.py batch hydration helper to prevent N+1 queries (approved in c665dc8). |
| E3 (ProcessCore) | docs/design.md §11.2–11.5; api_contracts.md §17.4b | Supervises P1–P6 across E1, E2 SQLite jobs & E4 endpoints over Windows spawn-safe multiprocessing | Gate 0 PPT numbered ProcessCore #01; Sprint 1 stabilized as E3 ProcessCore. P0 ACK collector & search reconnect loop hardened (commits cebae63, 34409ed). |
| E4 (WebVerse) | docs/api_contracts.md §17.4a; docs/design.md §§6–10, 17 | Authenticates against E2 SQLite; queries E1 via E3 TCP IPC (6100/6102) | Production UI redesign (c665dc8) removed internal dev jargon from student views and isolated OS/index diagnostics strictly into /admin (16 templates + campusconnect.css). |

## 3. Engine-Wise Implementation Register

| Engine ID | Module / Core Operation | Implemented Behaviour | Code / Commit Ref | Pending |
|---|---|---|---|---|
| E1 | docmind/tokenizer.py & docmind/extract/* | 7-step deterministic NFKC/hyphen-join tokenizer, aliases/stopwords, light suffix stemmer with digit-guard; PDF/DOCX/PPTX/TXT extractors | c043972 (docmind/) | None (OCR scanned PDF out of scope) |
| E1 | docmind/index/* (segment, wal, manifest, recovery) & inspect.py | Sorted terms.jsonl, 10-byte <IHHH> postings.bin, fsynced wal.log, atomic MANIFEST swap, K-way compaction & CLI inspector | c043972, d4a116c..c665dc8 | None (Sprint 3 long compaction tuning) |
| E1 | processcore/scoring.py & ranking_service.py | BM25F-lite (3·title + 2·tags + 1·body, K1=1.2, B=0.75, pre-filter IDF_cat, closed=0.5×) on TCP port 6101 | 7d2312a, c665dc8 | None |
| E2 | datavault/schema.sql & datavault/db.py | 14 normalized 3NF tables with FKs, CHECK(filled<=slots), ux_one_pending_request partial unique index & WAL busy_timeout=5000 | 61b1a00 | None |
| E2 | datavault/repos/* (teams, listings, resources, jobs, events, display) | CRUD + BEGIN IMMEDIATE accept_request() locking, mark_sold tombstones, SHA-256 dedup & batch UI display hydration | 61b1a00, c665dc8 | None |
| E2 | datavault/seed/* & datavault/baselines/* + manage.py | Seed datasets (309 indexed docs / 4 colleges) + Full Scan & SQLite LIKE comparison benchmark harness | 61b1a00, c665dc8 | Final UAT report (Sprint 3) |
| E3 | processcore/supervisor.py & processcore/heartbeat.py | P0 dependency-ordered spawn (P3→P4→P5→P2×2→P6→P1), 1s/5s shared-memory watchdog, exponential backoff (max 5/60s) & ACK requeue | 7d2312a, c665dc8 | None |
| E3 | processcore/ipc.py, worker.py, indexer_process.py, search_service.py | UTF-8 JSON/TCP Listener-Client with SHA-256 authkey, private duplex Pipe(duplex=True), single-writer WAL indexer, lock-free IndexSnapshot reload | 7d2312a, cebae63, 34409ed, c665dc8 | None |
| E4 | webverse/app.py & 6 routers (auth, search, resources, listings, projects, admin) | FastAPI ASGI routes, SessionMiddleware (8h, same_site='lax'), bcrypt(12), 401/403 RBAC, 20 MB magic-byte upload gate, thread-locked IPC reconnect | 942972f..c665dc8 | None (UI smoke UAT in Sprint 3) |
| E4 | webverse/external/external_process.py & 16 HTML templates + 739L CSS | P6 YouTube Data API v3 (2s timeout, course-code skip, 24h web_cache, 3-strike 300s breaker), responsive UI + custom graduation-cap SVG logo | d4a116c, 91d3bc0, c665dc8 | None |

## 4. Algorithm and Data Structure Implementation

| Engine | Algorithm / Data Structure | Input -> Observed Output | Edge Case Handled |
|---|---|---|---|
| E1 (DocMind) | 7-Step Digit-Guarded Tokenizer + Sorted Dict & <IHHH> Binary Postings + BM25F-lite | Input: 'ESP-32 Workshop & CS301' → ['esp32', 'workshop', 'cs301']; R-012 BM25F=4.945, E-005=6.371 | Digit-guard prevents stemming 'cs301'; zero-division guard returns idf=0.0 if df=0 or N=0 and norm=1.0 if avgdl<=0 |
| E1 (DocMind) | WAL Log Replay + Atomic MANIFEST Swap + K-Way Merge Compaction | Input: crash mid-segment_000002 write + wal.log seq=5 → Output: incomplete temp dir deleted, WAL seq=5 replayed, MANIFEST valid | Missing segment.meta.json on startup treats segment as uncommitted & cleans up safely |
| E2 (DataVault) | SQLite WAL + B-Tree Indexes + 7-Step BEGIN IMMEDIATE Atomic Slot Lock | Input: Concurrent accept(req_A) & accept(req_B) on slots=1 → Output: req_A='accepted' (filled=1, closed); req_B raises ValueError (409) | Losing thread waits up to busy_timeout=5000ms instead of crashing SQLITE_BUSY, then fails cleanly on slot check & rolls back |
| E3 (ProcessCore) | Private Duplex Pipe Dispatcher + ACK Collector + RefCounted IndexSnapshot | Input: Worker killed mid-job while 50 search readers hold v1 → Output: Pipe EOF requeues job (attempts+1), P0 respawns worker, v1 safe until refcount=0 | Eliminates multiprocessing.Queue kernel lock deadlock when child segfaults mid-get() |
| E4 (WebVerse) | Normalized Cache Lookup + Token Skip Filter + 3-Failure Sliding-Window Circuit Breaker | Input: q='CS301' → skipped (quota=0); q='esp32' after 3 HTTP 500s → status='fallback' with direct YouTube search URL | Course codes & single tokens <4 chars ('py') skipped; HTTP 403 quotaExceeded opens circuit for remainder of UTC day |

## 5. API / Interface and Data Exchange

| From -> To | API / Function | Input Sample | Actual Response | Real / Mock |
|---|---|---|---|---|
| Browser → E4 (WebVerse) | GET /api/search?q=esp32&top_k=5 | HTTP GET query q='esp32' | 200 JSON: normalized_terms=['esp32'], grouped resources/marketplace/projects/events enriched from DataVault | Real (Live + TestClient; unit mock for P4, real IPC in test_search_pipeline.py) |
| E4 (WebVerse) → E3/E1 (P4 Search) | ipc.request(search_conn, msg) [127.0.0.1:6100] | {'type':'search','q':'esp-32','top_k':5} | {'status':'ok','terms':['esp32'],'groups':{'R':{'total':23,'items':[...]}}} | Real IPC TCP+JSON+authkey |
| E3/E1 (P4 Search) → E1 (P5 Ranker) | ipc.request(rank_conn, msg) [127.0.0.1:6101] | {'type':'rank','terms':['esp32'],'stats':{'R':{'N':60,'avgdl':450}},'candidates':[...]} | {'groups':{'R':{'items':[{'doc_id':'R-012','score':4.945}]}}} | Real IPC TCP+JSON (Partial fallback verified when rank_conn=None) |
| E3 (P0 Dispatcher) → E3 (P2 Worker) | multiprocessing.Pipe(duplex=True) | {'type':'job','job_id':41,'op':'add','file_path':'...docx'} | {'type':'done','job_id':41,'spool':'spool/41.json','state':'extracted'} | Real Pipe IPC (Tested in test_worker.py & test_c2.py) |
| E4 (WebVerse) → E4/E3 (P6 External) | GET /api/web?q=esp32 → IPC 127.0.0.1:6102 | {'type':'web','q':'ESP32','max_items':3} | {'status':'ok'/'cached'/'fallback','items':[{'title':...,'url':...,'source':'youtube'}]} | Mock HTTP in test_external_process.py + Real YouTube v3 verified via .env |
| E4 / E3 → E2 (DataVault) | accept_request(conn, req_id) / display.get_many() | req_id=2 (slots=1, filled=0) or doc_ids=['R-026','M-010'] | Row dict {'status':'accepted'} or hydrated titles/prices/sold state | Real SQLite WAL queries |

## 6. Database, State and Transaction Implementation

| Engine | Operation / State | Expected Change | Actual Observed Change | Proof |
|---|---|---|---|---|
| E2 (DataVault) | teams_repo.accept_request() — Team Recruiting State | open -> closed when SUM(slots - filled) == 0; reject stale pending | Observed: team_posts.status='closed', filled==slots, losing concurrent thread raises ValueError | tests/concurrency/test_race_accept.py, test_teams.py |
| E2 / E3 (DataVault/ProcessCore) | jobs_repo lifecycle & crash reset | pending -> processing -> extracted -> indexed; crashed worker resets processing -> pending (attempts+1) | Observed: Killed worker test requeues job & finishes indexing after respawn | tests/unit/test_jobs.py, tests/concurrency/test_c2.py |
| E2 / E1 (DataVault/DocMind) | listings.mark_sold() → Index Tombstone | listing.status: active -> sold; enqueues 'delete' index job dropping M-doc from search | Observed: resp_after_sold['groups']['marketplace']['total'] == 0 in E2E pipeline | tests/unit/test_listings.py, tests/integration/test_search_pipeline.py |
| E2 / E4 (DataVault/WebVerse) | resources.create() Upload & SHA-256 Deduplication | New SHA-256 inserts row + UUID file + 'queued' job; duplicate SHA-256 rolls back & returns 409 | Observed: 201 Created then 409 duplicate_file on identical byte payload | tests/unit/test_resources.py, test_resource_polling.py |
| E4 / E2 (WebVerse/DataVault) | events CRUD & web_cache 24h TTL | draft -> published ('E' add) -> unpublished ('E' delete); web_cache caches normalized key 86,400s | Observed: Unpublished event disappears post-reload; cached YouTube payload served offline | tests/unit/test_events.py, test_external_process.py |

## 7. Concurrency, Security and Data Movement

| Check | Engine | Implementation / Decision | Test or Proof |
|---|---|---|---|
| Simultaneous Updates (Last Slot Race) | E2 (DataVault) | BEGIN IMMEDIATE upfront writer lock + CHECK(filled <= slots) + busy_timeout=5000 | test_race_accept.py (2 barrier-synchronized threads: 1 wins, 1 raises ValueError) |
| Lock-Free Concurrent Reads & Snapshot Swap | E1 / E3 (DocMind / ProcessCore) | Immutable disk segments + atomic IndexSnapshot pointer swap via MANIFEST + RefCount GC | test_c1.py & test_c4.py (50 concurrent search reader threads during hot reload) |
| Worker Crash & Zero Deadlock IPC | E3 (ProcessCore) | Private multiprocessing.Pipe(duplex=True) per worker instead of shared Queue; ACK collector requeues EOF jobs | test_c2.py & test_crash_recovery.py (subprocess kill & automatic respawn recovery) |
| Role-Based & Ownership Access Control | E4 (WebVerse) | bcrypt(cost=12), HMAC SessionMiddleware cookies (8h TTL, same_site='lax'), require_login(401), require_admin(403), row owner checks | test_admin_system_status.py, test_listing_and_project_ui.py, test_listings.py |
| Malformed Input & Upload Path Traversal | E4 / E1 (WebVerse / DocMind) | Stream read(MAX+1) enforces <=20 MB notes / <=2 MB images, _MAGIC binary header check, UUID-only disk paths, _escape_like(), Jinja autoescape + escHtml() | test_resources.py (0 B, 20MB+1, spoofed .pdf rejected 422), 0 API SQL f-strings |
| IPC Wire Safety & Data Copying Policy | E3 / E4 (ProcessCore / WebVerse) | UTF-8 JSON over TCP Listener/Client with 32-byte SHA-256 authkey (avoids pickle RCE); normal bounded copying via spool JSON justified over shared-mem pointers for crash safety | test_ipc.py (wrong authkey rejected; clean timeout handling) |

## 8. Build, Run and Git Evidence

| Engine | Run Steps / Command | Observed Output | Commit / Branch |
|---|---|---|---|
| All (Setup) | python manage.py init-db; python manage.py seed | Creates 14 SQLite WAL tables at data/campus.db; seeds 125 resources, 94 listings, 54 team posts, 42 events (309 indexed docs in MANIFEST v26) | c665dc8 (main) |
| E1 (DocMind) | python -m docmind.inspect --manifest; python -m docmind.inspect esp32; python manage.py benchmark --quick | Prints 7 segments, 309 docs, 'esp32' df(E=16,M=15,P=22,R=23); generates results/benchmark.csv & benchmark.png (27.71 ms vs 59.97 ms LIKE @ 20k) | c043972..c665dc8 |
| E2 (DataVault) | python -m pytest tests/unit/test_teams.py tests/unit/test_listings.py tests/unit/test_resources.py tests/unit/test_events.py tests/unit/test_jobs.py tests/concurrency/test_race_accept.py -q | 71 passed in 1.16s (0 failures, 0 double-booked slots) | 61b1a00..c665dc8 |
| E3 (ProcessCore) | python run_all.py  (or pytest tests/unit/test_ipc.py tests/unit/test_worker.py tests/concurrency/ -q) | Spawns P0–P6 cleanly (port 8000, IPC 6100–6102); E3 suite: 54 passed in 60.65s (0 failures) | 7d2312a, cebae63, 34409ed |
| E4 (WebVerse) | uvicorn webverse.app:app --port 8000; pytest ... tests/integration/test_search_pipeline.py -q | Serves / (200 OK), /docs, /search, /admin; E4 + Integration suite: 48 passed in 29.44s; Full Suite = 411 passed | 942972f, 91d3bc0, c665dc8 |

## 9. Testing — Mandatory Test Case Register

| Test ID / Engine | FR ID / Type | Input / Precondition | Expected Result | Actual Result | Pass / Fail |
|---|---|---|---|---|---|
| TC-E1-01 / E1 | FR-04 / Normal | Score R-012 (q='esp32', N=60, df=5, tf=[1,1,14], len=520, avgdl=450) | Score = 4.945 ± 0.002 | Observed: 4.945 within ±0.001; E-005=6.371 (test_scoring.py) | Pass |
| TC-E1-02 / E1 | FR-02 / Boundary | Tokenize 'ESP-32', 'CS301', and evaluate idf(N=60, df=0), norm(avgdl=0) | 'esp32', 'cs301' preserved; 0.0 and 1.0 safe bounds without ZeroDivisionError | Observed: exact token parity & safe boundary return (test_tokenizer.py, test_scoring.py) | Pass |
| TC-E1-03 / E1 | FR-05 / Boundary | Pack <IHHH> with TF=70000 (>uint16 max 65535); search unknown term 'xyzzy' | Capped safely at 65535; unknown term exits in sub-millisecond | Observed: packed without struct overflow; 0.019 ms empty lookup | Pass |
| TC-E1-04 / E1 | FR-06 / Failure | Simulate crash mid-segment before segment.meta.json + unflushed WAL entries | Cleanup orphan temp dir; replay WAL; 100% committed docs intact | Observed: all WAL docs recovered cleanly across 5 crash scenarios (test_crash_recovery.py) | Pass |
| TC-E1-05 / E1 | FR-15 / Perf | Run manage.py benchmark across 1k, 5k, 20k synthetic docs (50 queries × 5 runs) | Method C (Index) matches A result sets & beats Method B (LIKE) | Observed: 27.71 ms vs 59.97 ms LIKE @ 20k (2.2× faster, <100 ms) | Pass |
| TC-E2-01 / E2 | FR-09 / Normal | Accept pending join_request on open post with slots=2, filled=0 | Member inserted, filled=1, request='accepted', post remains 'open' | Observed: row inserted & filled incremented accurately (test_teams.py) | Pass |
| TC-E2-02 / E2 | FR-09 / Concurrency | Two threads barrier-race accept_request() on last 1 free role slot | 1 succeeds (accepted, filled=1, post='closed'); 2nd raises ValueError | Observed: 1 accepted, 1 rolled back cleanly; filled==1 (test_race_accept.py) | Pass |
| TC-E2-03 / E2 | FR-07 / Boundary | Upload empty 0 B file, exact 20 MB %PDF, and 20 MB + 1 B payload | 0 B and 20 MB+1 B rejected (422); 20 MB accepted | Observed: exact BVA enforcement verified (test_resources.py) | Pass |
| TC-E2-04 / E2 | FR-08 / Failure | Duplicate SHA-256 upload; negative price_inr=-1; non-existent listing ID | Rejected with 409 duplicate_file, CHECK/422, and 404 respectively | Observed: all invalid/duplicate mutations blocked (test_resources.py, test_listings.py) | Pass |
| TC-E3-01 / E3 | FR-11 / Normal | IPC round-trip Client -> spawned Listener with valid SHA-256 authkey | JSON echo returned cleanly over 127.0.0.1 TCP socket | Observed: bidirectional JSON round-trip succeeded (test_ipc.py) | Pass |
| TC-E3-02 / E3 | FR-11 / Security | Connect to IPC Listener using mismatched authkey or exceed recv timeout | Handshake rejected by multiprocessing Listener; TimeoutError raised cleanly | Observed: unauthorized client refused & timeout raised cleanly (test_ipc.py) | Pass |
| TC-E3-03 / E3 | FR-11 / Concurrency | 50 concurrent reader threads execute handle_search() during snapshot reload | Zero crashes/locks; readers complete cleanly while RefCount swaps snapshot | Observed: 0 errors across 50 parallel threads (test_c1.py, test_c4.py) | Pass |
| TC-E3-04 / E3 | FR-12 / Failure | Kill worker P2 mid-job via subprocess terminate / trigger socket [WinError 10054] | Supervisor detects stale heartbeat/EOF, requeues processing->pending & respawns | Observed: dead worker job requeued (attempts+1) and indexed (test_c2.py) | Pass |
| TC-E4-01 / E4 | FR-01 / Normal | GET / and GET /search?q=esp32; GET /static/css/campusconnect.css | 200 OK UI with grouped R/M/P/E cards & stylesheet without dev jargon | Observed: 200 OK verified in unit suite + 1280×800 live browser screenshots | Pass |
| TC-E4-02 / E4 | FR-10 / Security | Guest requests protected routes; student calls /api/admin/*; spoofed .exe as .pdf | 401/303 login redirect, 403 Forbidden for admin, 422 magic-byte rejection | Observed: 100% unauthorized & spoofed inputs blocked (test_admin_system_status.py, test_resources.py) | Pass |
| TC-E4-03 / E4 | FR-13 / Boundary | P6 _should_skip('py'), _should_skip('CS301') vs _should_skip('esp32') | Short (<4) & course codes skipped; 'esp32' allowed & cached 24h | Observed: quota saved on CS301/'py'; normalized cache hit (test_external_process.py) | Pass |
| TC-E4-04 / E4 | FR-13 / Failure | Simulate P4 unreachable OR 3 consecutive YouTube HTTP failures within 300s | 503 search_unavailable on P4 down; P6 opens circuit & serves fallback link | Observed: /api/search unaffected when P6 trips breaker (test_api_search.py, test_external_process.py) | Pass |
| TC-E2E-01 / All | FR-01..09 / E2E | Real DB inserts (.docx/.pptx) → Worker → Indexer → Live P4/P5 → /api/search → edit & mark_sold | Extracted body keyword searchable; price updates live; mark_sold removes item via tombstone | Observed: full 4-engine pipeline + update/delete passed (test_search_pipeline.py) | Pass |

## 10. Testing — Test Execution Evidence

| Test Group | How Test Was Run | Evidence File / Artifact | Date / Commit |
|---|---|---|---|
| E1 Suite (238 tests) | python -m pytest tests/unit/test_tokenizer.py ... test_crash_recovery.py test_search_quality.py -q | scratch/s2_evidence/ev_pytest_engines.png + docmind.inspect CLI + results/benchmark.png | 2026-12-18  \|  c665dc8 |
| E2 Suite (71 tests) | python -m pytest tests/unit/test_teams.py ... test_jobs.py tests/concurrency/test_race_accept.py -q | scratch/s2_evidence/ev_pytest_engines.png + scratch/s2_evidence/ev_git_and_db.png | 2026-12-18  \|  c665dc8 |
| E3 Suite (54 tests) | python -m pytest tests/unit/test_ipc.py tests/unit/test_worker.py tests/concurrency/test_c1.py test_c2.py test_c4.py -q | scratch/s2_evidence/ev_pytest_engines.png + tests/concurrency/ logs | 2026-12-18  \|  c665dc8 |
| E4 & E2E (48 tests) | python -m pytest tests/unit/test_api_search.py ... tests/integration/test_search_pipeline.py -q | scratch/s2_evidence/ev_pytest_engines.png + 4 captured 1280×800 browser UI screenshots | 2026-12-18  \|  c665dc8 |

## 11. Defect, Correction and Retest Register

| Defect ID / Symptom | Observed Problem | Cause / Correction | Fix Commit | Retest Result |
|---|---|---|---|---|
| D-01 / Search UI Hang | Browser /search hung forever showing 'Searching...' with zero /api/search fetch calls | Unescaped double quotes inside inline JS string in webverse/templates/search.html:353 caused client SyntaxError | 91d3bc0 | Re-ran UI search + test_api_search.py + 1280×800 browser capture → Pass |
| D-02 / IPC Drop [WinError 10054] | Live browser queries threw 503 after P4 search_service forcibly dropped persistent connection | Refactor moved _serve_api_connection outside search_main leaving hb_mod undefined (NameError) + orphan stub | 34409ed | Moved imports to module scope & added _real_p4_process regression test → Pass |
| D-03 / Concurrent Socket Interleave | Parallel /api/search calls interleaved IPC responses & left dead sockets unclosed after reset | Shared _search_conn/_external_conn lacked threading.Lock and _invalidate_search_conn skipped .close() | cebae63 → 34409ed | Added _search_lock/_external_lock + explicit close+retry in test_api_search.py → Pass |
| D-04 / YouTube Quota & Policy Gap | Initial external_process.py had unverified cache TTL assumption & missed userRateLimitExceeded error | Policy check confirmed 30-day max TTL (86,400s selected) & expanded quota error parser | d4a116c | Re-ran test_external_process.py (course code skip, 3-fail breaker, quota fallback) → Pass |
| D-05 / Concurrent Last-Slot Overbook | Deferred SQLite read-then-update risked two parallel leader clicks exceeding role slots | Missing upfront serialized write transaction lock under WAL mode | 61b1a00 (teams.py) | Wrapped accept_request() in BEGIN IMMEDIATE + CHECK(filled<=slots); verified test_race_accept.py → Pass |
| D-06 / Weak Secret & Jargon UI Leak | Early dev config used weak default IPC key & public home cards exposed engine names (ProcessCore/DocMind) | Security gate hardened 64-char .env key; UX redesign moved P0–P6 diagnostics cleanly to /admin | c665dc8 | Verified git-ignored .env + test_home_portal_and_stylesheet_serve_200 + 1280×800 UI check → Pass |

## 12. Engine Readiness and Remaining Work

| Engine ID | Works Now | Mocked / Scope Limit | Not Yet Done | Sprint 3 Dependency |
|---|---|---|---|---|
| E1 (DocMind / RankLogic) | 7-step tokenizer, PDF/DOCX/PPTX/TXT extractors, <IHHH> segments, WAL/MANIFEST recovery, K-way compaction, BM25F-lite, CLI inspect & 20k benchmark | Scanned image-only PDFs fall back to metadata_only (OCR out of scope) | Full end-to-end UAT load run with live multi-user uploads | Sprint 3 UAT & release KPI sign-off |
| E2 (DataVault) | 14 normalized SQLite WAL tables, repos, display hydration, BEGIN IMMEDIATE locking, SHA-256 dedup, 309 seeded docs & 71 tests | Standalone test suite uses temp SQLite fixtures in pytest | Formal Sprint 3 final RTM freeze & deployment backup script | Sprint 3 final RTM & release deployment guide |
| E3 (ProcessCore) | P0 supervisor, ordered P1–P6 spawn, duplex worker pipes, TCP/JSON authkey listeners (6100–6102), heartbeats, backoff respawn, RefCount snapshots | Individual unit tests (test_ipc, test_worker) isolate pipes/ports without full P1 UI | Sustained stress / chaos demo script rehearsal for Gate 4 | Sprint 3 continuous live stack validation & RCA report |
| E4 (WebVerse) | 6 FastAPI routers, 16 responsive HTML templates, 739L CSS, bcrypt/SessionMiddleware RBAC, 20 MB magic-byte gate, P6 YouTube circuit breaker | test_external_process.py mocks urllib.request; unit search API mocks P4 (live P4+P5+P6 tested in E2E & run_all.py) | Structured evaluator UAT walkthrough & HTTPS reverse-proxy deployment notes | Sprint 3 UAT sign-off & production TLS configuration notes |

## 13. Requirements -> Code -> Partial Test Mapping

| Req IDs | Engine / Code Reference | Test IDs | Result | Gap / Action |
|---|---|---|---|---|
| FR-01, FR-02, FR-03 | E1/E4: docmind/tokenizer.py, search_service.py, webverse/routers/search.py | test_tokenizer.py, test_search_service.py, test_api_search.py, test_search_pipeline.py | Pass (100%) | Monitor multi-process CI timing |
| FR-04, FR-05, FR-06 | E1/E3: processcore/scoring.py, docmind/index/{segment,wal,manifest,recovery}.py | test_scoring.py, test_segment.py, test_indexer.py, test_crash_recovery.py | Pass (100%) | Complete Sprint 3 compaction verification |
| FR-07, FR-08, FR-09 | E2/E4: datavault/repos/{resources,listings,teams}.py, docmind/storage.py, routers/* | test_resources.py, test_listings.py, test_teams.py, test_race_accept.py | Pass (100%) | Finalize UAT checklist in Sprint 3 |
| FR-10, FR-14 | E4/E2: webverse/{app.py,routers/auth.py,admin.py}, admin_dashboard.html | test_admin_system_status.py, test_listing_and_project_ui.py, test_events.py | Pass (100%) | Add Bandit security scan output to Sprint 3 release |
| FR-11, FR-12 | E3/E2: processcore/{supervisor,ipc,heartbeat,worker,indexer_process}.py, jobs.py | test_ipc.py, test_worker.py, test_jobs.py, test_c1.py, test_c2.py, test_c4.py | Pass (100%) | Ensure all 4 team GitHub collaborators push updates |
| FR-13 | E4: webverse/external/external_process.py, routers/search.py | test_external_process.py + live YouTube API & 24h web_cache check | Pass (100%) | Verify .env YouTube quota key before live demo |
| FR-15 / NFR-01..10 | E1/E2: manage.py benchmark, datavault/baselines/*, full suite | results/benchmark.csv, benchmark.png + 411/411 passing pytest checks | Pass (100%) | Final Gate 4 release freeze tag & UAT |

## 14. Weekly Progress Record — Weeks 10–13

| Academic Week | Expected Output | Completed Evidence / Status |
|---|---|---|
| Week 10 | Sprint 1 handoff, Sprint 2 backlog, first engine code | Completed Sprint 1 decomposition carry-forward; DataVault 14-table SQLite WAL schema & DocMind tokenizer/segment core implemented (commits d6ee0a6, 61b1a00, c043972). |
| Week 11 | Core engine increments and first partial tests | Implemented ProcessCore P0–P6 supervisor/IPC, WebVerse routers/auth/projects/dashboard, P6 YouTube circuit breaker, and unit + race test suites (7d2312a..86c5798). |
| Week 12 | Expanded modules, applicable checks, defects and retests | Executed debugging & hardening commits (91d3bc0, cebae63, 34409ed); built crash-recovery, integration pipeline & search quality tests; redesigned production WebVerse UI & verified 411/411 passing tests. |
| Week 13 | Gate 3 evidence pack and individual engine demonstration | Pushed full repo + CI to GitHub (Aryan-Patil01/campusconnect @ c665dc8), captured live per-engine pytest/docmind.inspect/DB proofs, finalized Chapter 5 Handbook & Review 4 PPT. |

## 15. Gate 3 / Review 4 Checklist

| Review Check | Status / Notes |
|---|---|
| Approved Sprint 1 design is referenced and changes documented | Yes — Templates 2 & 13 carry forward S1 E1–E4 + FR/NFR baselines cleanly. |
| Working core engine increment covering mandatory approved responsibility is runnable and tested for each student | Yes — E1 (238 tests), E2 (71 tests), E3 (54 tests), E4 (48 tests) = 411 passing. |
| Engine run steps and actual outputs provided | Yes — Template 8 + live docmind.inspect, benchmark.png & SQLite WAL captures. |
| Normal, boundary and failure partial tests executed | Yes — Template 9 documents normal, BVA (0 B / 20 MB+1 / df=0), and crash/timeout failures. |
| Additional state/concurrency/security/API tests completed where applicable | Yes — BEGIN IMMEDIATE thread race, 50-reader RefCount, bcrypt/RBAC & magic-byte checks verified. |
| Actual results, failures, corrections and retests recorded | Yes — Template 11 preserves 6 real bugs/fixes (91d3bc0, cebae63, 34409ed, d4a116c, 61b1a00, c665dc8). |
| Git history and requirement-to-test mapping available | Yes — Pushed to https://github.com/Aryan-Patil01/campusconnect.git + CI workflow + Template 13 RTM. |
| Mocks, deferred work and Sprint 3 dependencies clearly listed | Yes — Template 12 clearly separates unit mocks from real integration & lists Sprint 3 UAT/release work. |
| Each student can explain and demonstrate their own engine | Pending student walkthrough — fill [ENTER SRN] cells, complete AI Mentor & Miss Manasi S approval before Drive upload. |
