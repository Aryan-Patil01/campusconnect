# CampusConnect: Complete Project Document
### *One Search. Every Campus. Endless Connections.*
**Theme:** Multi-Process Search Engine with Persistent Index  |  **Team:** 4 students  |  **Duration:** 4 weeks

> **How to read this document.** Sections 1–5 explain the idea and show a full worked search example. Sections 6–13 are the detailed design. Sections 14–18 are the team's build guide (stack, engines, plan, tests). Sections 19–23 cover the theme fit, the demo script, scope, viva questions and the final statement.

## Contents

1. Complete CampusConnect Idea
2. Problem Statement
3. Critical Review of Our Concept
4. All Major Modules
5. Exact ESP32 Search Walkthrough
6. Resource Hub
7. Student Marketplace
8. Project & Hackathon Team Finder
9. Admin-Only Events & Tech Content
10. External Web / YouTube Results
11. Multi-Process Search Architecture
12. Persistent Inverted Index (Custom-Built)
13. Complete Working Flow
14. Recommended Tech Stack
15. Subject-Wise Concept Mapping
16. Dedicated Engine Details
17. Team Plan for 4 Members
18. Testing and Validation Plan
19. Why This Project Fits the Theme
20. Expected Final Demonstration
21. Scope Boundaries and Future Improvements
22. Top 15 Viva Questions
23. Final Project Statement

---

# Assumptions and decisions (read first)

1. **Team and skills:** The team fields were blank, so I call the members **M1–M4**. I assume everyone knows basic Python, HTML/CSS/JavaScript, SQL and Git, and nobody has built a search engine before. Primary stack is **Python (FastAPI + SQLite + our own index files)**, justified in Section 14.
2. **Timeline:** 4 weeks, and the demo is wanted as soon as possible. I plan a **demo-ready build by end of Week 3 (Day 21)**. Week 4 is hardening, benchmarks, documents and rehearsal. If the viva is called earlier, demo the Week-3 build.
3. **Where the notes differ from the concept document (I picked the better option):** (a) Unified Search is Module 1 in the notes but not a module in the document, so I follow the notes; (b) the notes exclude all user-generated news, while the document excludes only "unrestricted" news, so the stricter rule wins; (c) the document leaves ranking, index format and crash recovery open, so I fix these in Sections 11–12; (d) the document calls external search "optional", so I keep it as a real process but the product never depends on it. Full table in Section 3.2.
4. **Five subjects, four students:** the default proposal is accepted with two refinements, explained in Section 1.5.
5. **Ranking decision:** a custom BM25F formula (BM25 with field weights) with **per-category statistics**, so long PDFs and short listings aren't compared unfairly.
6. **Sample data:** all colleges, products and videos are fictional. The scores in Section 5 were computed with the exact formula, so they can be reproduced in code.
7. **Third-party facts:** anything about YouTube or other APIs, quotas or library behaviour is marked **VERIFY:**. No quota numbers are stated.
8. **Conventions:** doc IDs look like `R-012`. Prices are in ₹. Dates are relative to 21 Sep 2026. "Index" means our custom-built inverted index.

---

## 1. Complete CampusConnect Idea

### 1.1 Vision

CampusConnect is a **search-first platform for students of many colleges**. Today a student who wants to build an ESP32 project has to look for notes in one place, buy a board from somewhere else, find teammates in a group chat, and check for workshops on posters. CampusConnect replaces this with **one search bar**.

Type one word (say, `ESP32`) and you get everything the campus ecosystem knows about it, in clearly labelled groups:

| Group | What it answers |
|---|---|
| Academic Resources | "What can I read or reuse?" |
| Marketplace | "Who is selling the parts I need?" |
| Projects & Teams | "Who is building this, and can I join?" |
| Events & Tech Content | "What workshop or hackathon is coming up?" |
| Web Recommendations | "Which 2–3 outside videos or pages should I watch?" (shown separately) |

CampusConnect is **not a social network**. There are no feeds, chats, likes or comments. It is a search engine with structured content behind it.

### 1.2 Target users

| User | Need | What they do on CampusConnect |
|---|---|---|
| **Junior student** (e.g., Sem 5) | Notes, previous-year projects, cheap components | Searches, downloads, contacts sellers |
| **Senior / contributor** | Pass on notes and reports; sell old kits | Uploads resources, lists items |
| **Team lead** (project or hackathon) | Teammates with specific skills | Posts a team requirement, reviews join requests |
| **Skilled student without a team** | A worthwhile project to join | Searches a skill (e.g., "OpenCV") and sends "Request to Join" |
| **Admin** (club coordinator or faculty owner of the site) | Reach students with official opportunities | Publishes events and tech updates, moderates reports |
| **Guest** (professor, visitor) | See what the platform offers | Searches and views results without logging in |

### 1.3 Unique selling points (USP)

1. **One query, four content types, grouped.** Normal campus sites search only one collection.
2. **Cross-campus.** Content from many colleges sits together, and a college filter narrows it.
3. **Skills-to-team discovery through search.** Searching a technology also surfaces open team positions that need it.
4. **Curated, not noisy.** Only the admin publishes public events and tech content.
5. **A real search engine underneath.** It has a custom persistent inverted index, multiple cooperating processes, incremental indexing and crash recovery. This is the core of the college theme.

### 1.4 What CampusConnect is and is not

| It IS | It is NOT |
|---|---|
| A unified search over resources, listings, team posts and admin content | A social feed, forum or discussion board |
| A place to *contact* a seller or *request* to join a team | A payment gateway, delivery service or chat app |
| A demonstration of multi-process indexing, persistence and ranking | A wrapper around Elasticsearch, Meilisearch or SQLite FTS5 (these appear only as benchmark baselines) |

### 1.5 The five engines and the four students

The college wants five subjects shown, each with a named engine. In this project an **engine** is a *subsystem with its own code folder, APIs and demo moment*. It is not a separate search engine.

| Engine | Subject | One-line role | Owner |
|---|---|---|---|
| **WebVerse** | Web Technology | Web/API server, login, UI, external-search process | **M4** |
| **DataVault** | DBMS | Schema, SQL, transactions, metadata, baselines | **M3** |
| **ProcessCore** | Operating Systems | Process design, IPC, supervisor, search and ranking processes, recovery | **M1** |
| **DocMind** | Document Management System | Upload, storage, text extraction, tokenizer, custom index files | **M2** |
| **DevFlow** | Software Engineering | SRS, UML, testing, Git, CI, documentation | **Team-wide** (lead: M3) |

**The default split (four members own four engines, DevFlow is team-wide) is right, with two refinements.**

- **Why DevFlow can't belong to one student.** Software Engineering is a *way of working*, not a component. If one person owned it, the other three would have no SE evidence in the viva. So each member owns one DevFlow artifact for their own engine:
  - M1: sequence diagrams for the process flows and concurrency tests
  - M2: class/data diagrams and extraction/index unit tests
  - M3: SRS, ER diagram, test plan, Git rules (as lead)
  - M4: use-case diagrams, UI/API integration tests, CI setup
- **Why M3 leads DevFlow.** The DBMS work (schema and seed data) is front-loaded into Week 1 and stabilises early. That leaves M3 capacity in Weeks 3–4 for testing and documentation, and the ER diagram feeds the SRS. M3's *owned engine* remains DataVault, so "one engine each" still holds.

Two alternatives were rejected. One is giving one student two engines, which overloads them. The other is a fifth "owner" who owns nothing else, which the team size doesn't allow.

**Suggested assignment by strengths.** M1 takes ProcessCore (strongest with OS and Python, and the critical path). M2 takes DocMind (comfortable with data structures and file handling). M3 takes DataVault (SQL-minded and organised). M4 takes WebVerse (most comfortable with HTML/JS). Swap if your strengths differ, but keep M1 and M2 close together, because their code integrates most tightly.

### 1.6 Short glossary (terms used throughout)

| Term | Meaning |
|---|---|
| **Document** (in search) | Any searchable item: a PDF, a listing, a team post or an event post. |
| **Token / tokenization** | A token is one searchable word. Tokenization splits text into tokens (e.g., "ESP-32 board" → `esp32`, `board`). |
| **Inverted index** | A lookup table from **term → list of documents containing it**, like the index at the back of a book. |
| **Posting** | One entry in that list: which document, plus counts such as how often the term appears. |
| **Term frequency (TF)** | How many times a term appears in a document. |
| **IDF** | Inverse document frequency. Rare terms are worth more than common ones. |
| **BM25 / BM25F** | A standard relevance formula. The "F" version weights fields, so a title match counts more than a body match. |
| **Persistent index** | An index stored on disk, so it survives restarts. |
| **Incremental indexing** | Adding new documents without rebuilding the whole index. |
| **Segment** | An immutable index file. New documents go into a small "delta" segment, which is merged into the big one later. |
| **WAL (write-ahead log)** | A log written *before* changing data, so a crash can be replayed and repaired. |
| **Tombstone** | A marker saying "this document is deleted", used instead of editing segments in place. |
| **Process vs thread** | A process has its own memory and can crash without harming others. Threads share memory. |
| **IPC** | Inter-process communication: how processes exchange messages (queues, pipes, shared memory). |
| **Supervisor** | A parent process that starts child processes and restarts them if they die. |

---

## 2. Problem Statement

### 2.1 Concrete pain points

| # | Pain point (typical situation) | Who suffers |
|---|---|---|
| 1 | **Good notes are hard to rediscover.** A senior's ESP32 lab manual sits in a batch chat or a personal drive, and each year's juniors ask again. | Juniors, whole departments |
| 2 | **Knowledge is locked inside one college.** Reports and previous-year papers from another college would help, but nobody can see them. | Students at every college |
| 3 | **Components are hard to source quickly.** A student needs a board *this week*, while a senior has an unused one and nobody knows. | Project builders |
| 4 | **Teammate hunting is random.** After a hackathon is announced, students ask around in groups, and skills rarely match. | Hackathon aspirants, team leads |
| 5 | **Opportunities are scattered** across posters, chat groups and separate sites. | Everyone, especially first-years |
| 6 | **Search is per-silo.** Preparing one project means five searches on five platforms. | Everyone |

### 2.2 Why existing tools don't solve it

These are general observations about *types* of tools. Specific products have not been evaluated.

| Tool type | Good at | Gap for our problem |
|---|---|---|
| Messaging groups | Fast announcements | Poor search over time, no structure, no cross-college reach |
| Personal or shared cloud drives | Storing files | Access limited to invited people, no cross-campus discovery, no link to sellers or teams |
| General online marketplaces | Buying and selling at scale | Not campus-focused, not linked to notes, projects or teams |
| Event or hackathon listing sites | Announcing events | Team formation and study material live elsewhere |
| Web and video search | Tutorials | Doesn't know your campus's people, parts or projects |
| Social networks | Reach | Noisy, no structured search, off-topic content |

### 2.3 Problem statement (formal)

> Students of engineering colleges keep academic material, spare components, project ideas, team requirements and opportunities in separate, unsearchable places. As a result, they spend time re-finding what already exists, cannot discover teammates or components, and miss opportunities. There is no single, fast, ranked search that spans all these content types across colleges. This project builds one: a multi-process search engine with a persistent index that processes, indexes, retrieves and ranks heterogeneous campus content.

### 2.4 Success criteria (how we know we solved it)

| # | Criterion | How we measure |
|---|---|---|
| 1 | One query returns results from all four internal categories, grouped | Demo with "ESP32" (Section 5) |
| 2 | Search stays fast on a large collection | Benchmark on a synthetic corpus of about 20,000 documents; target well under 100 ms (**measure and report**; don't promise in advance) |
| 3 | Index survives a restart | Kill and restart the search service, then repeat the same query and get the same results |
| 4 | New content is searchable without a rebuild | Upload a resource and find it within seconds |
| 5 | A crashed worker is replaced automatically | Kill a worker process during the demo |

---

## 3. Critical Review of Our Concept

### 3.1 Seven honest weaknesses and how we fix each one

| # | Weakness / risk | Why it hurts | Fix |
|---|---|---|---|
| **W1** | **Over-scope.** Five modules, six-plus processes, five engines and a 23-section document in 4 weeks is a lot. | Half-finished modules make a weak demo. | Build a **generic content pipeline**. Every category is only a form, a DB table and a `to_index_doc()` function. Build the Resource Hub fully. Keep Marketplace, Team Finder and Admin feed **thin** (about 8 fields each). Keep a strict MVP/stretch list and a **feature freeze on Day 21**. |
| **W2** | **Cold start.** Search over empty categories looks broken, and you can't test ranking without data. A 300-document demo is also too small to *show* an index's speed advantage. | A weak demo and an unprovable benchmark. | Write a **seed script** for about 300 realistic items, including tricky cases (`esp-32`, `ESP32-CAM`, a sold item, a full team). Write a separate **synthetic corpus generator** (about 20,000 docs) for the benchmark only. |
| **W3** | **Ranking across content types isn't apples-to-apples.** A 40-page report and a 40-word listing have different lengths, and "ESP32" is common in listings but rare in notes. | One global score list would be unfair and confusing. | Use **per-category statistics** (IDF and average length computed per category) and **never merge into one list**. Show fixed groups, each sorted by its own scores. |
| **W4** | **"Isn't this just a SQL `LIKE` or FTS5 query?"** Examiners may ask. | We must prove the index is really ours and really faster. | Build the dictionary, postings, segments, WAL and BM25F **ourselves**. Use `LIKE` and (optionally) FTS5 **only as benchmark baselines**. Every member must be able to explain the on-disk format. |
| **W5** | **Trust, copyright and safety.** Users may upload copyrighted books, post fake listings, or expose phone numbers. | Legal and reputational risk, and a viva question. | Login for upload and contact. Contact details are visible only to logged-in students. Provide **Report** buttons and admin takedown. Add file type and size limits and a terms note on the upload page. Use only self-made or synthetic material in the demo. |
| **W6** | **Multiprocessing is where such projects break.** On Windows, Python starts child processes with "spawn" (re-importing the script), so unguarded code launches endlessly. Queues can deadlock, and zombie processes can linger. | Demo-day crashes. | Use **message passing only** (pipes and request/reply connections), with no shared mutable memory. Guard entry points with `if __name__ == "__main__":`. Use a **single-writer** indexer. Run a **supervisor with heartbeats**. Hold an **integration checkpoint on Day 7** with dummy processes. Test weekly on the **actual demo laptop's OS**. |
| **W7** | **Things outside our control.** YouTube API keys, quotas and network may fail live. Scanned PDFs have no extractable text, and files may be corrupt. | Blank sections or errors during the demo. | The external process has a **timeout, cache and fallback**, and internal results never wait for it. Pre-cache the demo queries. Failed extraction still indexes **title, tags and metadata** (status `metadata_only`). **OCR is out of scope.** |

### 3.2 Where the notes differ from the concept document

| Topic | Your notes | Concept document | Decision |
|---|---|---|---|
| Module list | Unified Search is Module 1, plus 4 content modules, plus External Web | 5 modules (4.1–4.5) with search described separately | **Your notes.** Search is the core, so it deserves module status. |
| Out of scope | No user-generated news at all | "Unrestricted" user-generated news excluded | **Your notes** (stricter, simpler). |
| External search | Separate process with timeout, cache and fallback | "Optional external-search process" | **Your notes.** It is a real process, and the MVP works without it. |
| Engines | Named engines; names may be improved | "Conceptual subsystems", not separate search engines | **Agree.** Names kept (they are clear), and each maps to real folders and APIs. |
| Index and ranking details | Requires custom index, BM25/TF-IDF, recovery | Only describes the idea | **Your notes**, detailed in Sections 11–12. |
| Filters | Category, college, semester, subject, date, price | Same | Kept. **MVP filters:** category, college, semester, price. The rest are stretch. |
| 5 subjects vs 4 students | Default proposal given | Silent | **Default plus refinements** (1.5). |

### 3.3 What was cut (unrealistic for 4 students in 4 weeks)

- OCR for scanned PDFs (metadata-only indexing instead)
- Semantic or AI meaning-based search, fuzzy or "did you mean" matching (stretch only)
- Personalised recommendations and analytics dashboards
- Email verification of college accounts and notifications (stretch)
- Multiple admin roles (there is one admin)
- Real-time updates such as websockets

---

## 4. All Major Modules

### 4.0 Module map and roles

```
                    ┌────────────────────────────────────────────┐
                    │      M1  UNIFIED SEARCH ENGINE (CORE)      │
                    │ query → index lookup → ranking → grouping  │
                    └───────▲──────────▲──────────▲─────────▲────┘
        feeds documents into the index │          │         │
  ┌──────────────┐  ┌────────────┐  ┌──────────────┐  ┌──────────────┐
  │ M2 Resource  │  │ M3 Market- │  │ M4 Project & │  │ M5 Admin     │
  │ Hub          │  │ place      │  │ Team Finder  │  │ Events/Tech  │
  └──────────────┘  └────────────┘  └──────────────┘  └──────────────┘
                                                        M6 External Web Results
                                                        (separate, never indexed)
```
(These "M" numbers are *module* numbers, not member numbers.)

| Action | Guest | Student | Admin |
|---|:-:|:-:|:-:|
| Search and view results | ✔ | ✔ | ✔ |
| Download, bookmark, report a resource | – | ✔ | ✔ |
| Upload a resource / create a listing / post a team | – | ✔ | ✔ |
| Contact a seller / Request to Join | – | ✔ | – |
| Publish events and tech content | – | – | ✔ |
| Hide or remove content, resolve reports | – | – | ✔ |

### 4.1 Module 1: Unified Search Engine (CORE)

| Aspect | Detail |
|---|---|
| **Purpose** | One query returns ranked, grouped results from all internal categories. |
| **Main features** | Single global search bar. Grouped results with counts. BM25F ranking. Filters (MVP: category, college, semester, price). Per-group "show more". *Stretch:* auto-suggest, term highlighting, "did you mean". |
| **Roles** | Everyone. |
| **Inputs** | Query text (up to 100 characters), optional filters, page number. |
| **Outputs** | JSON of groups (resources, marketplace, projects, events), each with total count, ranked items, score and metadata. Also `took_ms`, and a separate web section. |

### 4.2 Module 2: Student Resource Hub

| Aspect | Detail |
|---|---|
| **Purpose** | Share and discover notes, PPTs, papers, lab manuals, tutorials and project reports across colleges. |
| **Main features** | Upload with metadata (title, course code, subject, semester, department, college, tags). Text extraction and indexing. View, download, bookmark, report unsuitable or duplicate material. Exact-duplicate blocking through a file hash (MVP). |
| **Roles** | Student uploads, downloads and reports. Admin moderates. |
| **Inputs** | File (PDF, DOCX, PPTX, TXT) and metadata form. |
| **Outputs** | Resource page, download link, bookmark, and searchable index entries. |

### 4.3 Module 3: Student Marketplace

| Aspect | Detail |
|---|---|
| **Purpose** | Let students list technical components and books for sale or exchange, and be found through search. |
| **Main features** | Create, edit and mark a listing as Sold. Fields: item name, description, category, condition, price, college, and contact preference. "Contact Seller" reveals contact details to a logged-in student. Report listing. No payments or delivery. |
| **Roles** | Student (seller and buyer). Admin moderates. |
| **Inputs** | Listing form and optional photo. |
| **Outputs** | Listing page, searchable entry. A Sold listing is removed from the index (tombstone). |

### 4.4 Module 4: Project & Hackathon Team Finder

| Aspect | Detail |
|---|---|
| **Purpose** | Let students post a project or hackathon team requirement and let others find it by skill or technology. It is *not* social media. |
| **Main features** | Team post with description, team size, current members, required roles and skills, and status (Open or Closed). "Request to Join" with a short note. The owner Accepts or Rejects. |
| **Roles** | Student (owner or requester). Admin moderates. |
| **Inputs** | Team-post form, join request note. |
| **Outputs** | Team post page, request list, status updates, and a searchable entry. |

### 4.5 Module 5: Admin Opportunities & Tech Feed

| Aspect | Detail |
|---|---|
| **Purpose** | Official, curated events and technology content. Only the admin publishes. |
| **Main features** | Admin login. Create, edit and unpublish posts. Types: Hackathon, Workshop, Competition, Seminar, Internship/Opportunity, Tech Update, Announcement. Posts become searchable after indexing. |
| **Roles** | Admin only. Everyone else reads. |
| **Inputs** | Post form (title, type, body, date, link, tags). |
| **Outputs** | Post page and a searchable entry. |

### 4.6 Module 6: External Web Results

| Aspect | Detail |
|---|---|
| **Purpose** | Show 2–3 relevant YouTube or web resources, clearly separate from internal results. |
| **Main features** | Runs in its own process. Uses a timeout, a cache and a graceful fallback. Internal results never wait for it. |
| **Roles** | Automatic (no user action). |
| **Inputs** | The normalised query. |
| **Outputs** | Up to 3 items (title, link, source), or an empty list with a "Web suggestions unavailable" note. |

---

## 5. Exact ESP32 Search Walkthrough

### 5.1 Sample data (already in the platform)

Fictional colleges: **SIT** (Sunrise Institute of Technology), **LCE** (Lakeview College of Engineering), **NFI** (Northfield Institute). The ID prefix shows the category: `R` resource, `M` marketplace, `P` project, `E` event.

**Academic Resources**

| doc_id | Title | Type | Sem | College | Tags |
|---|---|---|---|---|---|
| R-012 | ESP32 Getting Started – IoT Lab Manual | Lab manual (PDF) | 6 | SIT | esp32, iot, lab |
| R-045 | Arduino vs ESP32 vs Raspberry Pi – Comparison Notes | Notes (DOCX) | 5 | LCE | esp32, arduino, raspberry-pi |
| R-028 | Smart Irrigation using ESP32 – Mini Project Report | Project report (PDF) | 7 | NFI | esp32, iot, report |
| R-019 | ESP-32 Wi-Fi Sensor Node Tutorial (written with a hyphen) | Tutorial (PDF) | 6 | SIT | wifi, sensors |
| R-031 | Embedded Systems Unit 4 – Microcontroller Peripherals (mentions ESP32 once) | PPT | 5 | LCE | unit-4, peripherals |

**Marketplace**

| doc_id | Title | Price | Condition | College | Note |
|---|---|---|---|---|---|
| M-007 | ESP32 DevKit V1 (30-pin) – Brand New | ₹450 | New | SIT | tags: esp32, microcontroller |
| M-011 | ESP32-CAM Module with USB Programmer | ₹550 | Like new | LCE | |
| M-019 | IoT Sensor Kit (DHT11, MQ-2, OLED) | ₹380 | Used | NFI | "esp32" only in tags |
| M-023 | ESP32 DevKit + Breadboard | ₹500 | Used | SIT | **Sold yesterday, removed from index** |

**Projects & Teams**

| doc_id | Title | Needs | Team | Status |
|---|---|---|---|---|
| P-014 | Smart Attendance using ESP32 + Face Recognition (hackathon) | Python/OpenCV, Embedded C | 2/4 | Open |
| P-021 | Campus Air Quality Monitor (ESP32 + MQ135) | Web dashboard (Flask/React) | 3/4 | Open |
| P-033 | ESP32 Home Automation Prototype | none | 4/4 | **Closed (team full)** |

**Events & Tech Content (admin-only)**

| doc_id | Title | Type | Date |
|---|---|---|---|
| E-005 | IoT & ESP32 Hands-on Workshop (2 days) | Workshop | 10–11 Oct 2026 |
| E-009 | SmartCampus IoT Hackathon 2026 | Hackathon | 7 Nov 2026 |
| E-012 | Tech Note: Choosing a Wi-Fi/BLE Microcontroller for Student IoT Projects | Tech update | published 2 Sep 2026 |

The demo collection is assumed to hold 120 indexed documents: 60 resources, 25 listings, 15 projects and 20 events.

### 5.2 State of the persistent index before the search

The index lives on disk as **segments**. `seg_000001` is the big base segment. `seg_000002` is a small delta segment holding documents added since the last merge (R-045 and E-012). A delete-marker (tombstone) record in the delta's document table marks M-023 as deleted.

Term dictionary entry for `esp32` (illustrative). The per-category document counts (`df`) shown here are what the Search process computes at query time from the live postings. Note that R-019's body says "ESP-32", but the tokenizer normalised it to `esp32` at indexing time.

```
term: "esp32"     df per category: R=5  M=3  P=3  E=3   (total 14)
postings:  doc_id | title_tf | tags_tf | body_tf
           R-012  |    1     |    1    |   14
           R-019  |    1     |    0    |    6
           R-028  |    1     |    1    |   22
           R-031  |    0     |    0    |    1
           R-045  |    1     |    1    |    5     (in delta segment)
           M-007  |    1     |    1    |    2
           M-011  |    1     |    1    |    2
           M-019  |    0     |    1    |    1
           P-014  |    1     |    1    |    4
           P-021  |    1     |    1    |    2
           P-033  |    1     |    1    |    4
           E-005  |    1     |    1    |    3
           E-009  |    0     |    1    |    2
           E-012  |    0     |    0    |    2     (in delta segment)
tombstones: M-023
```

Document lengths (in tokens) sit in a separate per-segment table.

### 5.3 Step-by-step: from typing "ESP32" to grouped results

| # | Where / process | Engine | What happens |
|---|---|---|---|
| 1 | **Browser** | WebVerse | The student types `ESP32`. JavaScript waits about 300 ms after the last keystroke, then sends **two independent calls**: `GET /api/search?q=ESP32` and `GET /api/web?q=ESP32`. Web results never block internal results. |
| 2 | **Web/API server** (P1) | WebVerse | Validates the query (length, characters) and assigns a `request_id`. It sends the query to the Search process over a **request/reply connection** and waits up to 2 s for the reply. |
| 3 | **Search process** (P4) | ProcessCore + DocMind | Normalises the query with the **same tokenizer used at indexing time**: `ESP32` → `["esp32"]`. Looks up the term in the in-memory dictionary and reads postings from **both** `seg_000001` and `seg_000002`. Drops deleted documents (M-023). Applies filters using small metadata stored beside the index (no database needed). Result: **14 candidates**. |
| 4 | **Ranking process** (P5) | ProcessCore | Receives the candidates, tf values, document lengths and the per-category statistics. Computes BM25F (5.4), multiplies by a status factor (a closed team ×0.5), sorts each category and keeps the top 5. |
| 5 | **Web/API server** | DataVault + WebVerse | Fetches **display data** (titles, snippets, prices, team spots) for the top IDs with a single batched SQL query (`WHERE id IN (...)`). The index finds; **the database holds the truth**. Live status such as "2/4 spots" comes from here. |
| 6 | **External-search process** (P6) | WebVerse | (In parallel with steps 2–5.) Checks its cache for `esp32`. On a miss it calls the video-search API with a **2 s timeout**, keeps 3 results and caches them. On failure it returns an empty list. |
| 7 | **Browser** | WebVerse | Renders the four internal groups as soon as they arrive. Web recommendations appear separately when their call returns. |
| 8 | **User action** | DataVault | For example, "Request to Join" on P-014 sends `POST /api/projects/14/requests`, which becomes a database transaction (status `Pending`). It does *not* touch the index. |

DevFlow shows up in the logs and tests. Every request carries a `request_id`, which is logged at each step.

Target (measure it yourselves): the internal path in steps 2–5 should take tens of milliseconds on this small collection, and the web call is capped at about 2 seconds.

### 5.4 Ranking: worked numbers

**Formula preview** (full explanation in Section 12). For a one-term query:

```
weighted_tf = 3·tf_title + 2·tf_tags + 1·tf_body
norm        = (1 − b) + b · (doc_length / avg_doc_length_of_category)
saturation  = weighted_tf · (k1 + 1) / (weighted_tf + k1 · norm)
IDF         = ln( 1 + (N − df + 0.5) / (df + 0.5) )      # per category
score       = IDF · saturation · status_factor
Parameters: k1 = 1.2, b = 0.75
```

**Per-category statistics:**

| Category | N (docs) | avg length (tokens) | df("esp32") | IDF |
|---|---:|---:|---:|---:|
| Resources | 60 | 450 | 5 | 2.406 |
| Marketplace | 25 | 55 | 3 | 2.005 |
| Projects | 15 | 90 | 3 | 1.520 |
| Events | 20 | 130 | 3 | 1.792 |

**Worked example, R-012** (length 520 tokens):

- IDF = ln(1 + (60 − 5 + 0.5)/(5 + 0.5)) = **2.406**
- weighted_tf = 3×1 + 2×1 + 1×14 = **19**
- norm = 0.25 + 0.75 × (520/450) = **1.117**
- saturation = 19 × 2.2 / (19 + 1.2 × 1.117) = **2.055**
- **score = 2.406 × 2.055 = 4.945**

**All results** (scores are comparable only *within* a category):

| doc_id | weighted_tf | length | status factor | Final score |
|---|---:|---:|---:|---:|
| R-012 | 19 | 520 | 1.0 | **4.945** |
| R-045 | 10 | 300 | 1.0 | 4.856 |
| R-028 | 27 | 1400 | 1.0 | 4.748 |
| R-019 | 9 | 380 | 1.0 | 4.736 |
| R-031 | 1 | 900 | 1.0 | 1.708 |
| M-007 | 7 | 48 | 1.0 | **3.819** |
| M-011 | 7 | 52 | 1.0 | 3.789 |
| M-019 | 3 | 60 | 1.0 | 3.091 |
| P-014 | 9 | 90 | 1.0 | **2.950** |
| P-021 | 7 | 70 | 1.0 | 2.926 |
| P-033 | 9 | 110 | **0.5 (closed)** | 1.447 |
| E-005 | 8 | 120 | 1.0 | **3.454** |
| E-009 | 4 | 160 | 1.0 | 2.916 |
| E-012 | 2 | 210 | 1.0 | 2.100 |

Things worth noticing (good viva material):

- R-028 mentions ESP32 22 times but ranks below R-012. It is a long report (length normalisation), and repeated mentions have diminishing returns (saturation).
- The "ESP-32" tutorial R-019 is found only because the tokenizer merged `ESP-32` into `esp32`.
- P-033 stays visible but drops down, because the team is full.
- M-023 never appears, because a tombstone removed it.
- P-014 and P-021 are nearly tied. That is normal, and ties are the reason we test ranking (Section 18).

### 5.5 What the student sees

```
┌───────────────────────────────────────────────────────────────────┐
│ 🔎 [ ESP32                                         ]  [ Search ]  │
│ Filters: Category ▾  College ▾  Semester ▾  Price ≤ ₹ ____        │
├───────────────────────────────────────────────────────────────────┤
│ 📚 ACADEMIC RESOURCES (5)                                         │
│  1. ESP32 Getting Started – IoT Lab Manual   PDF · Sem 6 · SIT    │
│  2. Arduino vs ESP32 vs Raspberry Pi – Notes DOCX · Sem 5 · LCE   │
│  3. Smart Irrigation using ESP32 – Report    PDF · Sem 7 · NFI    │
│  [ Download ] [ Bookmark ] [ Report ]                             │
│ 🛒 MARKETPLACE (3)                                                │
│  1. ESP32 DevKit V1 (30-pin) – New     ₹450 · SIT                 │
│  2. ESP32-CAM Module + Programmer      ₹550 · LCE                 │
│  [ Contact Seller ]                                               │
│ 👥 PROJECTS & TEAMS (3)                                           │
│  1. Smart Attendance using ESP32 + Face Recognition               │
│     Needs: Python/OpenCV, Embedded C · Team 2/4 · Open            │
│     [ Request to Join ]                                           │
│  3. ESP32 Home Automation Prototype    Team full (4/4) · Closed   │
│ 📅 EVENTS & TECH CONTENT (3)                                      │
│  1. IoT & ESP32 Hands-on Workshop · 10–11 Oct 2026                │
│  2. SmartCampus IoT Hackathon 2026 · 7 Nov 2026                   │
├───────────────────────────────────────────────────────────────────┤
│ 🌐 WEB RECOMMENDATIONS (external, not part of CampusConnect)      │
│  • "ESP32 tutorial for beginners" (sample video title, illustr.)  │
│  • "Getting started with ESP32" (sample video title, illustr.)    │
└───────────────────────────────────────────────────────────────────┘
```
The video titles are placeholders. Real ones come from the external API.

### 5.6 Trimmed API response (the contract between engines)

```json
{
  "query": "ESP32",
  "normalized_terms": ["esp32"],
  "took_ms": 38,
  "groups": {
    "resources": {
      "total": 5,
      "items": [
        {"doc_id": "R-012", "title": "ESP32 Getting Started – IoT Lab Manual",
         "score": 4.945, "college": "SIT", "semester": 6, "snippet": "..."}
      ]
    },
    "marketplace": {"total": 3, "items": []},
    "projects":    {"total": 3, "items": []},
    "events":      {"total": 3, "items": []}
  }
}
```
(`items` shortened here. The full JSON contracts are in Section 17.4.)

### 5.7 What happens when something fails

| Failure | Behaviour |
|---|---|
| Video API times out or quota is exhausted | Web section shows "Web suggestions unavailable". Internal results are unaffected. |
| Search process crashes mid-query | The supervisor restarts it. It reloads the index from disk, and the API returns "temporarily unavailable, retry" (or retries once). |
| Ranking process is slow or dead | The API server times out after 2 s and shows an error. The supervisor restarts the process. |
| Database briefly locked | The API returns the ranked IDs with minimal info, or retries once. Searching itself needs no database. |

### 5.8 Who did what (summary by engine)

| Engine | Contribution in this walkthrough |
|---|---|
| **WebVerse** | Search bar, two parallel calls, API server, rendering, external-search process |
| **DataVault** | Display data and live status (spots, prices) through batched SQL; the join request as a transaction |
| **ProcessCore** | The search and ranking processes, connections, supervisor, restart and recovery |
| **DocMind** | Tokenizer (`ESP-32` → `esp32`), segments (base and delta), tombstones, postings format |
| **DevFlow** | `request_id` logging, tests for this exact scenario, documentation |

---

## 6. Resource Hub (Upload, Metadata, Processing, Actions)

### 6.1 Metadata fields

| Field | Type / rule | Used for |
|---|---|---|
| `title` | required, ≤150 chars | search (weight 3) |
| `description` | optional, ≤1000 chars | search body |
| `resource_type` | enum: notes, ppt, previous-year-paper, lab-manual, tutorial, project-report | search tags and filter |
| `course_code`, `subject` | text (e.g., `CS301`, "Embedded Systems") | search tags and filter |
| `semester` | 1–8 | filter |
| `department`, `college` | dropdown (college list managed by admin) | filter |
| `tags` | up to 10, comma-separated | search tags (weight 2) |
| `file` | see 6.2 | body text and download |
| system fields | `uploader_id`, `sha256`, `size`, `created_at`, `download_count`, `status` | management |

### 6.2 Supported file types

| Type | Support | Notes |
|---|---|---|
| PDF (text-based) | ✔ MVP | Scanned PDFs have no text layer, so they are indexed by metadata only. |
| DOCX, PPTX | ✔ MVP | Legacy `.doc` and `.ppt` are rejected ("save as DOCX/PPTX"). |
| TXT / MD | ✔ MVP | Trivial to extract, so good for tests. |
| Images, scans | ✘ | OCR is out of scope. |
| ZIP (code bundles) | Stretch | Download-only, metadata indexed. |

Limits (configurable): max **20 MB**, and only the first **100 pages/slides** are extracted, so a worker can't be tied up by a huge file.

VERIFY: how your chosen extraction libraries (Section 14) handle password-protected or corrupted files on your own sample files.

### 6.3 Processing pipeline

| Step | What happens | Owner |
|---|---|---|
| 1 | **Validate** the extension, size and *magic bytes* (PDF starts with `%PDF`; DOCX/PPTX are ZIP files starting with `PK`). | WebVerse |
| 2 | **SHA-256 hash** the file. If a resource with the same hash exists, reject it as a duplicate. | DocMind |
| 3 | **Store** the file as `storage/resources/<year>/<uuid>.<ext>`. The user's filename is never used as a path. | DocMind |
| 4 | **Insert** the `resources` row (status `queued`) and an `index_jobs` row in one transaction. Return "uploaded, processing" immediately. | DataVault |
| 5 | A **worker** extracts text, cleans it and tokenizes each field, then writes a **spool file** `spool/<job>.json`. Status becomes `extracted`. | DocMind + ProcessCore |
| 6 | The **indexer** adds it to the index (Section 12). Status becomes `indexed`. | DocMind |
| 7 | The page shows a status badge: Processing → Ready. | WebVerse |

Failure handling: each job gets up to 3 attempts. After that the status is `failed` if the file is unreadable, or `metadata_only` if only the text is unusable. In the `metadata_only` case the title, tags and description are still indexed, so the resource is findable.

### 6.4 Download, bookmark, report

| Action | Behaviour |
|---|---|
| **Download** | Served through an authenticated API endpoint (never a public file path). Increments `download_count`. |
| **Bookmark** | Row in `bookmarks(user_id, resource_id)`. The user has a "My bookmarks" page. |
| **Report** | Reason enum: inappropriate, duplicate, copyright, wrong metadata. It creates a `reports` row (status `open`). The admin can dismiss the report or hide the resource. Hiding sends a **delete job** to the indexer (tombstone). |

---

## 7. Student Marketplace

### 7.1 Listing fields

| Field | Rule |
|---|---|
| `title` | required, ≤120 chars (weight 3) |
| `description` | ≤1000 chars (body) |
| `category` | enum: microcontroller, sensor, module, kit, tool, book, other (goes into search tags) |
| `condition` | new / like_new / used |
| `listing_type` | sell / exchange / free |
| `price` | integer ₹ ≥ 0 (used for the price filter) |
| `college` | dropdown |
| `contact_method` | email, phone, or campus handle (seller's choice) |
| `photo` | optional, one image ≤2 MB |
| `status` | active / sold / removed |

### 7.2 Contact-seller flow (no chat, no payments)

1. A guest sees "Login to contact seller".
2. A logged-in student clicks **Contact Seller**.
3. The server checks that the listing is `active` and that the student isn't the seller.
4. It logs a `contact_events` row (buyer, listing, time) and returns the seller's contact details plus a suggested message ("Hi, is the ESP32 DevKit still available?").
5. Buyer and seller continue *outside* the platform.
6. The seller sees "N students requested your contact" and marks the item **Sold**.

Marking a listing sold triggers a delete job, which is how M-023 disappeared in the Section 5 walkthrough. Editing a listing (e.g., the price) triggers a re-index (the new version shadows the old one).

### 7.3 Moderation basics

| Mechanism | Detail |
|---|---|
| Report button | Reasons: spam, fake, prohibited item, wrong category |
| Admin queue | Open reports; actions are dismiss / remove listing / warn user |
| Rules shown on the create form | Technical and academic items only, and no payment requests inside descriptions |
| Contact reveal | Logged-in users only |
| Stretch | Auto-expire listings after 60 days; limit contact reveals per user per day |

---

## 8. Project & Hackathon Team Finder

### 8.1 Team post fields

| Field | Rule |
|---|---|
| `title`, `description` | title ≤120 chars |
| `type` | project / hackathon |
| `event_ref` | optional link to an admin event (e.g., E-009) |
| `team_size` | target size (2–10) |
| `roles_needed` | list of `{role, skills, slots}`, e.g., `{"Python/OpenCV dev", "python, opencv", 1}` |
| `tags` | up to 10 (with the skills from `roles_needed`, these feed the search tags field) |
| `join_by` | optional deadline |
| `college` | dropdown |
| `status` | open / closed / completed |

Current members are **derived** from a `team_members` table and are not typed in by hand, so the "2/4" count can never disagree with the truth.

### 8.2 "Request to Join" flow

1. A student opens a post and clicks **Request to Join**.
2. They choose a role (from `roles_needed`), write a short note (≤300 chars) and submit. This creates `join_requests(status='pending')`.
3. The owner sees the requests and clicks **Accept** or **Reject**.
4. **Accept** runs one database transaction: verify the post is still open and the role still has a free slot → insert into `team_members` → decrement the free slots → if all slots are filled, set the post to `closed`.
5. If the post closed, the indexer receives a re-index job (the status factor becomes 0.5, as seen with P-033).
6. On acceptance, the owner sees the requester's contact details. There is no chat.

### 8.3 Status handling

| Object | States and transitions |
|---|---|
| Join request | `pending → accepted / rejected / withdrawn` (requester may withdraw while pending) |
| Team post | `open → closed` (full, or owner closes) `→ completed`; the owner may reopen a closed post |

Rules: you can't request to join your own team; only one pending request per (user, post); no requests on a closed post. The "two accepts for the last slot" race is handled by the transaction (a DBMS concept for DataVault to demo).

---

## 9. Admin-Only Events & Tech Content

### 9.1 Admin authentication

| Aspect | Design |
|---|---|
| Account | **One** admin account, created by a setup script (`python manage.py create-admin`). There is **no admin registration endpoint**. |
| Passwords | Stored as a salted hash from a standard library, never as plain text (library choice in Section 14). |
| Session | Signed cookie or token, expiring after a fixed time. |
| Authorization | Every `/admin/*` route passes through one `require_admin` check (role must equal `admin`). Ordinary users get 403. |
| Abuse control | Stretch: lock login for 15 minutes after 5 failures. On a real deployment, use HTTPS. |

### 9.2 Content types

| Type | Key fields |
|---|---|
| Hackathon, Competition | title, body, event date, registration link, tags |
| Workshop, Seminar | title, body, date, venue/link, tags |
| Internship / Opportunity | title, body, deadline, link, tags |
| Tech Update | title, body, tags |
| Announcement | title, body |

All posts also carry `status` (draft / published / unpublished) and `published_at`.

### 9.3 How a post becomes searchable

1. Admin saves a post as **draft** (not indexed).
2. Admin clicks **Publish**. The status becomes `published` and an `index_jobs` row is created.
3. The same pipeline as resources runs. There is no file, so the worker only normalises and tokenizes the text.
4. The indexer adds it (visible within seconds).
5. **Unpublish** or **delete** sends a delete job (tombstone).

Past events stay findable but carry a "Past" badge. A recency boost is a stretch feature.

---

## 10. External Web / YouTube Results

### 10.1 Recommended API and approach

Use the **YouTube Data API v3 search endpoint** (`search.list`) for video recommendations. It is free to start with an API key. For a no-API fallback, use a plain link to a YouTube search page (`https://www.youtube.com/results?search_query=<query>`). It costs no quota, so it is the last-resort fallback.

**VERIFY (official docs) before relying on any of the following:**

| Check | Where | Why |
|---|---|---|
| Current **daily quota** and the **cost of one `search.list` call** | YouTube Data API "Quota" documentation and your Cloud console quota page | Decides how many searches per day the demo can afford. No numbers are stated here because they can change. |
| How to create and restrict an **API key** | Google Cloud console docs | Required setup. |
| **Terms / developer policies**: allowed **caching duration**, required attribution and display rules | YouTube API Services Terms and Developer Policies | Our cache TTL must not exceed what is allowed. Start with a short TTL (e.g., 30–60 minutes) and adjust after reading. |
| Error format when **quota is exceeded** | API error reference | Our code must recognise it and switch to fallback mode. |
| Fields returned (title, video id, channel, thumbnail) | `search.list` response reference | Defines what we display. |
| Whether an alternative **web** search API is available on a free tier | Provider docs | No provider is recommended here, because availability changes. YouTube plus the fallback link is enough for the MVP. |

### 10.2 The external-search process (P6)

```
receive {request_id, query}
key   = "-".join(tokenize(query))            # "ESP32" and "esp-32" share one cache entry
if skip_rules(query): return []              # too short, or looks like a course code
if circuit_open(): return fallback(query)    # recent failures or quota exhausted
hit = cache.get(key)                         # SQLite table web_cache(key, json, fetched_at)
if hit and not expired(hit): return hit
try:
    r = http_get(api_url, timeout=2s)        # short timeout, single attempt
    items = top3(parse(r))
    cache.put(key, items); return items
except (Timeout, HTTPError, QuotaError):
    record_failure()                         # after 3 failures: circuit open for 5 min
    return fallback(query)                   # stale cache if present, else "search on YouTube" link
```

| Concern | Decision |
|---|---|
| Separate process | A crash or hang here can never affect internal results. The API server calls it with its own 2.5 s timeout, and the browser makes a separate call. |
| When to call | A "Include web results" checkbox (default on). Skip for very short queries and course-code-like queries, to save quota. |
| Cache | Keyed by normalised query, with a TTL (see the VERIFY row above). Pre-warm the demo queries before the viva. |
| Quota exhausted | Set a cooldown flag until the next day and serve fallback only. Never retry in a loop. |
| Display | Separate section, labelled "External, not hosted on CampusConnect". Max 3 items. Never indexed. |
| Secrets | The API key lives in an environment variable or `.env` file and is **never committed to Git**. |
| Privacy | Send only the query text, never user identity. |

---

## 11. Multi-Process Search Architecture

### 11.1 The processes

| ID | Process | Count | Responsibility | Restart safe because |
|---|---|:-:|---|---|
| P0 | **Supervisor** (+ dispatcher thread) | 1 | Starts children in order, watches heartbeats, restarts, assigns jobs | It keeps no unique state; the ledger holds the truth |
| P1 | **Web/API server** | 1 | HTTP, login, forms, orchestrates a search, batched SQL for display | Stateless (signed-cookie sessions) |
| P2 | **Document-processing workers** | 2–3 | Extract text, clean, tokenize, write spool files | Jobs are in the ledger; a lost job is retried |
| P3 | **Indexer** (single writer) | 1 | The only process that writes index files (WAL, segments, merge, manifest) | Recovers from WAL and manifest |
| P4 | **Search / query process** | 1 | Query tokenizing, postings lookup, filters, candidate gathering | Reloads the index from disk |
| P5 | **Ranking process** | 1 | BM25F scoring, status factor, top-K per category | Fully stateless |
| P6 | **External-search process** | 1 | Video API, cache, fallback | Cache is on disk |

### 11.2 Diagrams

**A. Query path (synchronous)**
```
Browser ──HTTP──► P1 Web/API ──request/reply──► P4 Search ──request/reply──► P5 Ranking
                     │                              │ reads a snapshot
                     │                              ▼
                     │                       [ INDEX ON DISK ]
                     ├──SQL──► [ SQLite ]  (display data, live status)
                     └──request/reply──► P6 External ──HTTPS──► video API
```

**B. Indexing path (asynchronous)**
```
Browser ─upload─► P1 Web/API ─► storage/ + SQLite job ledger (status: queued)
                                        │ polled every ~500 ms
                                        ▼
                                Dispatcher (inside P0)
                          pipe │                │ pipe
                               ▼                ▼
                         P2 Worker 1      P2 Worker 2     extract → clean → tokenize
                               └───── spool/<job>.json ─────┘
                                        │ spool path sent over the indexer's pipe
                                        ▼
                                P3 Indexer (single writer)
                  WAL ─► segment (tmp → rename) ─► MANIFEST (atomic replace)
                                        │ "reload" message
                                        ▼
                                P4 Search (loads the new snapshot)
```

**C. Supervision tree and start order**
```
P0 Supervisor
 ├─ 1. P3 Indexer   (recovers the index first, then signals READY)
 ├─ 2. P4 Search    (starts after READY)
 ├─ 3. P5 Ranking
 ├─ 4. P2 Workers 1..N
 ├─ 5. P6 External
 └─ 6. P1 Web/API   (last, so the site never opens before search works)
shared memory: heartbeat[ ]  (one slot per process)
```

### 11.3 IPC mechanisms and justification

| Path | Mechanism | Why this one |
|---|---|---|
| Supervisor ↔ each worker | **One duplex Pipe per worker** (jobs out, acknowledgements back), waited on together with `multiprocessing.connection.wait` | A *private* channel per worker means killing one can never leave a shared lock held and block the others (the trap with a shared Queue). |
| Dispatcher → Indexer | One Pipe (single producer, single consumer) carrying small messages (`job_id`, spool path) | Small messages; the **ledger** is the durable truth, so a lost message is recovered by re-scanning. |
| API → Search → Ranking, API → External | **Request/reply connections** (`multiprocessing.connection` Listener/Client on localhost, with a shared secret key) | Simple call-and-response, timeouts via `poll()`, and a restarted server just accepts new connections. A shared `multiprocessing.Queue` was rejected here because a killed process can corrupt it or leave it locked (VERIFY: the Queue warnings in the official Python `multiprocessing` docs). |
| Indexer → Search: "new snapshot" | A small "reload" message on the same connection type; fallback: Search polls the manifest version every second | Push for speed, poll for safety. |
| Heartbeats | **Shared memory** array (`multiprocessing.Array`), one slot per process | Tiny, fast, and each slot has exactly **one writer**, so no lock is needed. |
| Bulk data (uploads, spool, index files) | **Files on disk** (the OS page cache shares them for free) | Large data shouldn't travel through pipes. Pass *paths*, not payloads. |

Rejected: `multiprocessing.shared_memory` for the index (manual synchronisation, hard to persist) and one shared Queue for all workers (the killed-consumer lock problem).

### 11.4 Startup, supervision and heartbeats

```
def supervisor_main():
    hb = Array('d', N_PROCS)                      # heartbeats in shared memory
    start(indexer);  wait_until(ready_flag)       # index recovered before anyone reads it
    start(search); start(ranking); start_workers(N); start(external); start(api)
    while True:
        for p in processes:
            dead = not p.is_alive()
            hung = now() - hb[p.slot] > 5         # no heartbeat for 5 s
            if dead or hung:
                if hung: p.kill()
                if p.restarts_last_minute < 5: restart(p, backoff=2**p.recent_restarts)
                else: mark_degraded(p)            # stop crash loops; show on /health
        dispatcher_tick()                         # assign jobs, requeue lost ones
        sleep(1)
```
Every child runs `while True: work(); hb[my_slot] = now()`. Start with `if __name__ == "__main__":` guards everywhere (see W6). VERIFY: run uvicorn from inside a child process on your demo laptop in Week 1.

### 11.5 What happens when one process crashes

| Process | Detected by | Recovery | User impact |
|---|---|---|---|
| Web/API | `is_alive()` | Restart (stateless) | A few seconds unreachable |
| Worker | Pipe EOF + `is_alive()` | Its job returns to `pending` (attempts+1) and a new worker is spawned | Upload takes slightly longer; other workers unaffected |
| Indexer | `is_alive()` | Restart → run recovery (12.7) → resume; jobs wait safely in the ledger | New uploads stay "Processing" longer; **search unaffected** |
| Search | Connection refused | Restart → reload manifest snapshot (12.8) | Brief error, then normal |
| Ranking | Connection error | Restart (stateless) | Brief |
| External | `is_alive()` | Restart | None on internal results |
| Supervisor | Manual | On start, kill stale PIDs listed in a pidfile, then start normally | Full outage (accepted for a mini project) |

### 11.6 Why multiprocessing beats threads or a single process here

| Criterion | Single process | Threads | Processes (ours) |
|---|---|---|---|
| **CPU-heavy** text extraction | Blocks searching | In standard CPython the GIL stops threads running Python code in parallel, so no speed-up (VERIFY your Python version; experimental free-threaded builds differ) | Real parallelism on multiple cores |
| **Crash isolation** | One bug kills everything | A crash or corrupt object can take down the whole process | A dead worker changes nothing else |
| **Search stays responsive** while indexing | No | Sometimes | Yes: separate processes |
| **Demo value** (kill and recover) | None | Weak | Strong |
| **Cost** | Lowest | Low | Higher memory and serialization, mitigated by passing paths and keeping messages small |

Honest note: threads are perfectly fine for the I/O-bound parts (the API server handles requests concurrently). We use processes where isolation and CPU parallelism matter.

**OS concepts also demonstrated:**
- *Synchronisation:* the single-writer rule (mutual exclusion by design) plus a writer lock file.
- *Deadlock:* avoided because no process ever holds more than one lock, and every wait has a timeout.
- *Scheduling (stretch):* run workers at lower priority so queries stay fast. VERIFY: how to set process priority on your OS.

---

## 12. Persistent Inverted Index (Custom-Built)

### 12.1 Design at a glance

The index is a set of **immutable segments** plus a **manifest** (a small file naming the current segments) and a **WAL**. New content goes to small delta segments, which are merged later. Everything is written to a temporary name and then renamed, so a crash can never leave a half-written file in use.

```
data/
  campus.db                     SQLite: metadata + job ledger
  storage/                      uploaded originals
  spool/                        processed docs waiting for the indexer
  index/
    MANIFEST.json               current snapshot (replaced atomically)
    MANIFEST.prev.json          previous good manifest
    wal.log                     write-ahead log (append-only)
    segments/
      seg_000001/               base segment
      seg_000002/               delta segment
        segment.meta.json       counts, per-category N and length sums, checksums (written LAST)
        terms.jsonl             term dictionary
        postings.bin            binary postings
        docs.jsonl              per-document records
```

### 12.2 Tokenization and normalization

One function, `tokenize(text)`, is used by workers (at indexing time) and by the Search process (at query time). If the two ever differ, searches silently miss documents.

| Step | Rule | Example |
|---|---|---|
| 1 | Unicode NFKC normalise, lowercase | `ESP32` → `esp32` |
| 2 | **Join rule:** letters + hyphen/underscore + digits merge | `ESP-32` → `esp32`, `wroom-32` → `wroom32` |
| 3 | Small **alias map** (`aliases.json`, ~20 entries) | `wi-fi` → `wifi`, `c++` → `cpp`, `node.js` → `nodejs` |
| 4 | Split on remaining non-alphanumerics | `ESP32-CAM` → `esp32`, `cam` |
| 5 | Drop **stop words** (~100 common English words) and 1-character tokens, except a keep-list (`c`, `r`) | "the", "of" dropped |
| 6 | **Light stemming** for purely alphabetic tokens of length ≥4: strip plural `-s/-es/-ies`, `-ing`, `-ed` | `sensors` → `sensor` |
| 7 | **Tokens containing digits are never stemmed** | `esp32` stays `esp32` |

Known limitation (say it in the viva): `ESP 32` with a *space* is not merged. Course codes such as `CS301` work as single tokens. A Porter stemmer is an optional upgrade.

**Field mapping** (what feeds each weighted field):

| Category | `title` (×3) | `tags` (×2) | `body` (×1) | Facets (for filters) |
|---|---|---|---|---|
| Resource | title | tags + course code + subject + resource type | description + extracted text | college, semester, subject, department, date |
| Marketplace | title | category + condition + tags | description | college, price, condition, state |
| Project | title | tags + skills from roles | description | college, state (open/closed), type |
| Event | title | type + tags | body | date, type |

Document length = total tokens across all fields after stop-word removal.

### 12.3 Term dictionary and postings (on-disk format)

**`terms.jsonl`** holds one sorted line per term. Loaded into a Python `dict` at startup:
```
{"t":"esp32","off":48210,"n":14}      # n postings starting at byte offset off in postings.bin
```

**`postings.bin`** stores, for each term, `n` fixed-size records (`struct` format `<IHHH`, 10 bytes each), sorted by ordinal:

| Bytes | Field | Meaning |
|---|---|---|
| 4 | `ordinal` | row number in this segment's `docs.jsonl` |
| 2 | `tf_title` | occurrences in the title (capped at 65535) |
| 2 | `tf_tags` | occurrences in tags |
| 2 | `tf_body` | occurrences in the body |

**`docs.jsonl`** has one line per document. Category comes from the ID prefix; length is stored here.
```
{"o":0,"id":"R-012","len":520,"f":{"college":"SIT","sem":6,"subject":"IoT","date":"2026-08-30"}}
{"o":1,"id":"P-014","len":90,"f":{"college":"SIT","state":"open"}}
{"o":7,"id":"M-023","del":true}        # tombstone: "newest segment wins, and this one is deleted"
```

**`segment.meta.json`** holds per-category document counts and length sums (for `N` and `avgdl`), file sizes and checksums. It is written **last**: a segment without it is incomplete and ignored.

**Newest segment wins.** When a document is updated, its new version goes into a newer segment, and older segments' copies are ignored. A delete is a newer record saying `del:true`. Merging later removes the dead copies physically.

**Size estimate** (measure it, don't trust it): 20,000 docs × ~150 distinct terms ≈ 3 million postings × 10 bytes ≈ 30 MB. The dictionary for ~100k terms fits easily in RAM.

### 12.4 Storage choice

| Option | Pros | Cons | Verdict |
|---|---|---|---|
| **Flat files: JSONL + binary postings** | Fully custom, easy to explain byte by byte, human-inspectable, atomic rename works | We write the code | **Chosen** |
| Postings as a SQLite table | Very easy | The "index" becomes just another SQL feature; weaker as a custom-index claim | Fallback if the binary format causes trouble |
| One pickle/JSON file | Simplest | Whole-file rewrite, not incremental, corruption-prone | Rejected |
| Embedded key-value store | Robust | Hides the internals we must demonstrate; extra dependency | Rejected |
| Elasticsearch / Meilisearch / SQLite FTS5 | Strong engines | Not custom | **Baselines only** (12.11) |

### 12.5 Ranking formula (BM25F-lite)

```
weighted_tf(t,d) = 3·tf_title + 2·tf_tags + 1·tf_body
norm(d)          = (1 − b) + b · len(d) / avgdl(category)
score(d,q)       = status_factor(d) · Σ over query terms t of
                   IDF_cat(t) · weighted_tf · (k1 + 1) / (weighted_tf + k1 · norm(d))
IDF_cat(t)       = ln( 1 + (N_cat − df_cat(t) + 0.5) / (df_cat(t) + 0.5) )
k1 = 1.2   b = 0.75   status_factor: open/active = 1.0, closed team = 0.5
```

- **k1** controls saturation (more repeats help less and less). **b** controls length penalty (0 = ignore length, 1 = full).
- Honest note: true BM25F normalises each field's length separately. We use one total length. It is simpler and easy to defend as a "BM25F-lite".
- `N_cat`, `avgdl_cat` and `df_cat` are computed over the *whole* live collection, **before** filters, so filtering never changes scores.
- Statistics are per category (W3 in Section 3).

**Worked example, two-term query "esp32 workshop" in Events** (N=20, avgdl=130, df(esp32)=3, df(workshop)=4):

| Doc | Term | weighted_tf | norm | Term score |
|---|---|---:|---:|---:|
| E-005 (len 120; title, tag and 2 body hits on both terms) | esp32 | 3+2+3 = 8 | 0.942 | 1.792 × 1.928 = 3.454 |
| | workshop | 3+2+2 = 7 | 0.942 | 1.540 × 1.894 ≈ 2.918 |
| | **Total** | | | **6.371** |
| E-009 (len 160; esp32 in tags and body only; "workshop" once in body) | esp32 | 2+2 = 4 | 1.173 | 2.916 |
| | workshop | 1 | 1.173 | ≈ 1.408 |
| | **Total** | | | **4.323** |

E-005 wins because it matches both terms and matches them in the title.

**Ranking process pseudocode:**
```
def rank(msg):                       # msg: candidates, df, stats, doc lengths, states
    for doc in msg.candidates:
        cat = doc.id[0]
        s = 0
        for t, (tt, tg, tb) in doc.tfs.items():
            idf = ln(1 + (N[cat] - df[cat][t] + .5) / (df[cat][t] + .5))
            w   = 3*tt + 2*tg + tb
            s  += idf * w * (K1 + 1) / (w + K1 * (1 - B + B * doc.len / avgdl[cat]))
        doc.score = s * (0.5 if doc.state == "closed" else 1.0)
    return {cat: sorted(docs, key=score, reverse=True)[:K] + total_count for each cat}
```

### 12.6 Incremental indexing (delta segments + merge)

```
Indexer main loop (single thread):
  loop:
    msg = pipe.poll(0.5)
    if msg:
        seq = wal.append({"op": "add"/"del", "doc": doc_id, "spool": path}); wal.fsync()
        buffer.add(read_spool(path))
    if len(buffer) >= 20 or buffer.age >= 5s or commit_requested:
        seg = write_segment(buffer)      # into seg_N.tmp/, fsync files, write meta LAST, rename dir
        manifest.add(seg, last_wal_seq=seq)   # write MANIFEST.tmp, fsync, os.replace()
        notify(search, "reload")
        mark_jobs_indexed(); rotate_wal(upto=seq); delete_spool(upto=seq)
        buffer.clear()
    if delta_count >= 4: merge_all()
```
- **Flush** every 5 s or 20 documents, so an upload is searchable within about 5 seconds. A "commit now" admin button makes the demo instant.
- **Merge** = merge-sort all segments' terms; keep only the newest live copy of each document; drop tombstones; renumber ordinals; write one new segment; switch the manifest atomically; delete old segments after Search confirms the new manifest (or after a grace period).

### 12.7 Crash recovery (WAL + atomic replace)

The **commit point** is the single `os.replace(MANIFEST.tmp → MANIFEST.json)`. VERIFY: Python `os.replace` atomicity notes for your OS and filesystem.

| Crash happens… | On disk | Recovery on restart |
|---|---|---|
| A. After WAL append, before segment write | WAL entry, spool file | Replay WAL from spool → rebuild buffer → flush |
| B. Mid segment write | `seg_N.tmp/` half-written | Delete `*.tmp`; replay WAL |
| C. Segment renamed, manifest not yet updated | Orphan segment dir | Delete orphan; replay WAL (rebuilds the same segment) |
| D. Manifest updated, WAL/DB not cleaned | Manifest `last_wal_seq` covers entries | Skip WAL entries ≤ `last_wal_seq`; mark jobs indexed |
| E. During merge | Unreferenced new segment | Delete it; the old segments are still in the manifest, so nothing is lost |
| F. Manifest damaged | Unreadable JSON | Use `MANIFEST.prev.json`, then replay WAL |

Recovery algorithm: read manifest (fallback to prev) → delete `*.tmp` and unreferenced segment dirs → replay WAL entries after `last_wal_seq` (if a spool file is missing, set that job back to `pending` in the ledger) → flush → signal READY. Adding the same document twice is harmless (newest wins), which makes replay **idempotent**.

### 12.8 Index reload on restart (Search process)

1. Read `MANIFEST.json` → list of segments.
2. For each segment: load `terms.jsonl` into a dict, load `docs.jsonl` into a list, open `postings.bin`.
3. Build `latest` (doc_id → newest segment and ordinal, minus tombstones) and per-category `N` and `avgdl`.
4. Set READY in shared memory and print "Index recovered: X docs, Y terms, Z ms". This is a demo moment.

### 12.9 Concurrency control: writer vs readers

| Rule | Effect |
|---|---|
| Segments are **immutable** | Readers never see a half-changed file |
| Writer builds new files **beside** the old, then commits with one atomic manifest replace | Readers see the old or the new snapshot, never a mix |
| Search loads the new snapshot in the background, then swaps one reference | In-flight queries finish on the old snapshot with no locks |
| **Single writer**, enforced by a lock file with the PID (stale locks detected by checking the PID) | No write-write conflicts |
| Never hold two locks; every wait has a timeout | Deadlock is impossible by construction |
| **Windows note:** an open file can't be deleted, so old segments are removed only after Search has released them, with retry | Avoids `PermissionError` on the demo laptop |

### 12.10 Benchmark plan (with vs without index)

| Item | Plan |
|---|---|
| Data | Synthetic corpus generator (Zipf-distributed vocabulary plus seeded technical terms): **1k, 5k, 20k** (optionally 50k) documents |
| Queries | 50 fixed queries: rare terms, common terms, two-term queries, an absent term. The same set for every method. |
| Methods | (A) Python full scan of raw text · (B) SQLite `LIKE '%term%'` · (C) **our index** · (D) optional FTS5 baseline |
| Metrics | Latency mean / p50 / p95 (ms), index build time, index size on disk, upload-to-searchable seconds, restart recovery time |
| Method | Warm-up runs, 5 repetitions, same laptop, results saved to CSV and plotted as a chart |
| Sanity check | A and C must return the **same set** of matching documents for each query (correctness before speed) |
| Multiprocessing benchmark | Index 200 sample files with 1 vs 2 vs 4 workers and report the time (speed-up depends on your CPU cores, so report what you measure) |

### 12.11 Optional baselines

Elasticsearch, Meilisearch and SQLite FTS5 may appear **only** as comparison rows in the benchmark. VERIFY: whether FTS5 is compiled into your Python's SQLite build (`CREATE VIRTUAL TABLE ... USING fts5`), and for the others, installation effort and licence terms. If any is awkward, skip it. The project doesn't depend on them.

---

## 13. Complete Working Flow (End to End)

```
UPLOAD                                                        SEARCH
──────                                                        ──────
 1 Student submits file + metadata (Browser)                  9  Student types "ESP32" (Browser)
 2 P1 validates, hashes, stores file                         10  P1 → P4: query message
 3 P1: DB transaction: resource row + job row (queued)       11  P4: tokenize → postings → filter
 4 Dispatcher assigns job → P2 worker (pipe)                 12  P4 → P5: candidates + statistics
 5 P2: extract → clean → tokenize → spool file               13  P5: BM25F → top-K per category
 6 Dispatcher forwards spool path → P3 Indexer (pipe)       14  P1: batched SQL for titles/status
 7 P3: WAL → segment → manifest (atomic) → "reload"          15  P6: video results (parallel, timeout)
 8 P4 loads new snapshot; job = indexed                      16  Browser: grouped results + filters
                                                             17  ACTION: download / contact seller /
        ─────────── same index feeds both sides ───────────      request to join → DB transaction
```

**Resource status through the pipeline:**
`queued → processing → extracted → indexed`, with `failed` (after 3 attempts) or `metadata_only` as exits. Each change is written to the ledger so every crash point in 11.5 and 12.7 has a defined recovery.

**Where each step lives:**

| Steps | Engine |
|---|---|
| 1, 16, 17 (UI side) | WebVerse |
| 3, 14, 17 (DB side) | DataVault |
| 4, 10, 12 and process supervision | ProcessCore |
| 2, 5, 7, 11 | DocMind |
| Logging and tests across all steps | DevFlow |

**Example:** the upload of R-045 (the comparison notes) passes steps 1–8. About 5 seconds later, step 11 finds it in the delta segment, and it appears as result #2 in the Resources group.

---

## 14. Recommended Tech Stack

### 14.1 Primary vs alternative

| Layer | **Primary stack (recommended)** | **Alternative** |
|---|---|---|
| Language | Python 3.11+ | Python 3.11+ |
| Backend framework | **FastAPI + Uvicorn** | **Django** |
| Database | **SQLite** (WAL mode) | SQLite (Django ORM) |
| Frontend | Server-rendered **Jinja2 templates + vanilla JavaScript** (`fetch`) + one CSS framework served from `/static` | Django templates + vanilla JavaScript |
| File storage | Local folders (`storage/`, `spool/`) | Same |
| Multiprocessing | Standard library `multiprocessing` | Same |
| Text extraction | `pypdf`, `python-docx`, `python-pptx` | Same |
| Testing | `pytest`, FastAPI `TestClient`, `pytest-cov` | `pytest-django` or Django's test runner |

The search core (tokenizer, index, processes) is **identical in both**. Only the web layer changes.

### 14.2 Comparison by your criteria

| Criterion | FastAPI (primary) | Django (alternative) |
|---|---|---|
| **Learning curve** | Small: routes are plain functions. You write SQL and forms yourself. | Bigger framework to learn, but many things come built in. |
| **Multiprocessing support** | Neutral. Uvicorn runs as one child process under our supervisor. | Neutral. Run the server as a child process; the ORM needs care in child processes. |
| **Free cost** | Free | Free |
| **Ease of demo** | Auto-generated API docs page (`/docs`) is a nice viva prop | Built-in admin panel is a nice prop |
| **Speed of building CRUD modules** | Slower: forms, auth and admin are hand-written | **Faster:** auth, admin, forms and ORM come built in |
| **DBMS syllabus visibility** | **Better:** raw SQL is visible, and transactions are written by hand | The ORM hides SQL (you can still use raw SQL and transactions) |
| **Fit with team skills** | Best if the team knows basic Python and SQL | Best if two or more members already know Django well |

**Honest recommendation:** use **FastAPI** by default, because it keeps the web layer small and puts SQL and transactions in plain view for the DBMS engine. **Switch to Django** if at least two members already have real Django experience. Its built-in auth and admin could save several days of WebVerse work. Do not switch for any other reason, and decide by Day 2. Don't mix them.

**Considered and rejected:** Node.js/Express (a second language, and multi-process handling and PDF/DOCX libraries are less familiar for this team) and Java Spring Boot (heavier setup, and slower for a 4-week build). Both are workable, but neither beats the Python route for this project.

### 14.3 Libraries and choices

| Need | Choice | Notes / VERIFY |
|---|---|---|
| Web server | `fastapi`, `uvicorn` | VERIFY: running Uvicorn from inside a child process on your OS (Week 1 spike). |
| File upload | `python-multipart` | VERIFY: FastAPI needs it for form and file uploads. |
| Templates | `jinja2` | Auto-escaping helps against XSS. |
| Sessions | Signed cookie (`itsdangerous` / Starlette sessions) | VERIFY: current setup steps in the docs. |
| Password hashing | `bcrypt` (or `argon2-cffi`) | Never store plain passwords. |
| PDF text | `pypdf` | VERIFY: extraction quality on your sample PDFs. `pdfminer.six` is an alternative. PyMuPDF is powerful, but VERIFY its licence terms before using it. |
| DOCX / PPTX text | `python-docx` / `python-pptx` | VERIFY: text inside tables and text boxes. |
| HTTP client (P6) | `requests` or `httpx` | Set explicit timeouts. |
| Process priority (stretch) | `psutil` | VERIFY: behaviour on Windows. |
| Testing | `pytest`, `pytest-cov` | |
| Database | `sqlite3` (standard library) | Enable WAL mode and a `busy_timeout` (VERIFY the exact PRAGMA usage in the SQLite docs). |
| Frontend styling | One small CSS framework, **downloaded and served locally** | The demo must not depend on the internet. |

Starter `requirements.txt` (names only; VERIFY that each installs on your Python version): `fastapi uvicorn jinja2 python-multipart itsdangerous bcrypt pypdf python-docx python-pptx requests pytest pytest-cov`

---

## 15. Subject-Wise Concept Mapping

### 15.1 Web Technology (WebVerse)

| Concept | Where it appears in CampusConnect |
|---|---|
| Client–server architecture, HTTP request/response | Browser ↔ Web/API server (11.2A) |
| HTTP methods and status codes | `GET` search, `POST` upload, `PATCH` request decision; 201, 400, 401, 403, 404, 409 (duplicate file or full team), 413 (file too large), 503 (search unavailable) (17.4) |
| REST API design and JSON | All `/api/*` endpoints (17.4) |
| HTML forms and multipart upload | Resource upload, listing and team-post forms |
| CSS and responsive layout | Grouped results page, mobile view |
| JavaScript, DOM, `fetch`/AJAX, debouncing | Search bar with two parallel calls (5.3, step 1) |
| Sessions, cookies, authentication, role-based authorization | Student vs admin; `require_admin` (9.1) |
| Web security: XSS, SQL injection, CSRF, upload safety | Template escaping, parameterised queries, magic-byte check (6.3) |
| Server-side templating | Jinja2 pages |
| API documentation (OpenAPI) | Auto-generated `/docs` page |
| Timeouts and error handling for remote calls | External web results (Section 10) |

### 15.2 DBMS (DataVault)

| Concept | Where it appears |
|---|---|
| ER model | ER diagram of the 14 tables (17.5) |
| Relational schema, primary, foreign, unique and composite keys | `team_members(post_id, user_id)`, foreign keys everywhere (17.5) |
| **Normalization (1NF–3NF)** | Roles in `team_roles` instead of a list in a column; `tags` deliberately kept as text because it is only used for indexing (a documented trade-off) |
| Constraints (`CHECK`, `NOT NULL`, `UNIQUE`, partial unique index) | `filled ≤ slots`; one pending request per user per post (17.5) |
| SQL: DDL, DML, joins, aggregates | Repos, "My requests" join, admin counts |
| **Indexes (B-tree), `EXPLAIN QUERY PLAN`** | `ix_resources_filter`, `ix_jobs_status`; before/after demo |
| **Transactions and ACID** | Accept join request; upload row + job row (8.2, 6.3) |
| Concurrency control, isolation, locking | Two accepts for the last slot; WAL mode; `BEGIN IMMEDIATE` |
| Query optimisation | Batched `WHERE id IN (...)` for result display; avoiding the N+1 query pattern |
| Database index vs inverted index | Benchmark method B vs C (12.10) |
| Backup and recovery | Copy of `campus.db`; the durable job ledger |

### 15.3 Operating Systems (ProcessCore)

| Concept | Where it appears |
|---|---|
| **Process creation, parent–child lifecycle** | Supervisor spawning P1–P6 (11.4) |
| Process vs thread; the GIL | Why workers are processes (11.6) |
| **IPC: pipes, connections, shared memory** | Per-worker pipes, request/reply connections, heartbeat array (11.3) |
| **Synchronisation:** mutual exclusion, producer–consumer | Single-writer indexer, lock file; dispatcher (producer) and workers (consumers) (12.9) |
| **Deadlock** (conditions, avoidance) | One-lock rule, timeouts, the shared-Queue killed-consumer hazard (11.3) |
| **Scheduling** | FIFO job dispatch; lower priority for workers (stretch) (11.6) |
| **File systems:** atomic rename, `fsync`, directories | Segment `tmp → rename`, manifest replace (12.7) |
| Memory management: page cache, `mmap`, virtual memory | Reading postings, index in memory (12.8) |
| Process termination, signals, exit status | The "kill a worker" demo |
| Fault tolerance, checkpointing, log-based recovery | WAL replay, crash-point table (12.7) |

### 15.4 Document Management System (DocMind)

| Concept | Where it appears |
|---|---|
| Document lifecycle (create, store, retrieve, delete) | Upload → indexed → hidden or deleted (6.3, 6.4) |
| Metadata management, classification, tagging | Resource metadata fields (6.1) |
| Storage organisation | `storage/resources/<year>/<uuid>.<ext>` |
| Format handling and content extraction | PDF/DOCX/PPTX/TXT adapters (6.2) |
| Duplicate detection | SHA-256 hash (6.3) |
| Access control and audit trail | Login-only download, `download_count`, `contact_events`, `reports` |
| **Information retrieval:** tokenization, stop words, stemming, inverted index, TF-IDF/BM25 | Section 12 |
| Versioning and retention | "Newest segment wins", tombstones (12.3) |
| Search with facets/filters | College, semester, price filters (4.1) |

### 15.5 Software Engineering (DevFlow)

| Concept | Where it appears |
|---|---|
| **SDLC model** | Incremental + Agile-lite: weekly increments, daily 10-minute stand-up, checkpoints on Days 7/14/21 (17.1) |
| **SRS** (functional and non-functional requirements) | `docs/srs.md` (built from Sections 1–13) |
| **UML** | Use-case (actors), class/data, sequence (search and crash recovery), activity (upload), state (job and join request), component/deployment (processes) |
| Modularity, interfaces, separation of concerns | Engine boundaries, API contracts (17.4) |
| **Testing** (unit, integration, system, regression) | Section 18 |
| **Version control**, branching, code review | 17.7 |
| Continuous integration | `pytest` on every pull request |
| Risk management | Risk register (17.10) |
| Estimation, planning, definition of done | 17.1, 17.8 |
| Configuration management, releases | Tags `cp1`, `cp2`, `cp3`, `v1.0-demo` |
| Defect tracking, documentation | Issue tracker, README, viva notes |

---

## 16. Dedicated Engine Details

### 16.1 WebVerse Engine (Web Technology): owner M4

| Item | Detail |
|---|---|
| **Responsibilities** | Web/API server, login, sessions and roles, all pages and JavaScript, input validation and security, the external-search process (P6), API documentation |
| **Deliverables** | Search page with grouped results and filters; resource upload/detail; marketplace list/detail/contact; team post and requests pages; admin dashboard and feed; login; REST API with `/docs`; P6 with timeout, cache and fallback; responsive layout with all assets served locally |
| **Files owned** | `webverse/**` (`app.py`, `routers/`, `templates/`, `static/`, `external/external_process.py`) |
| **APIs exposed** | The HTTP API (17.4) and `GET /health` |
| **APIs consumed** | DataVault repo functions; ProcessCore `search_client.search()`; DocMind `validate_upload()` and `store_file()`; the web-request message to P6 |
| **Concepts** | Section 15.1 |
| **Demo** | Type ESP32 and show the grouped page; switch the API key off and show the web-section fallback; upload a file and show its status badge change; log in as a student and get a 403 on `/admin`; open the `/docs` page |

**Viva questions**
1. *Why are web results a separate call?* Internal results must never wait for a slow third-party API, and the two can fail independently.
2. *How do you prevent SQL injection and XSS?* Parameterised queries only, template auto-escaping, and `textContent` (not `innerHTML`) in JavaScript for user text.
3. *Authentication vs authorization?* Authentication proves who you are (password hash check, signed cookie). Authorization decides what you may do (`require_admin` on every admin route).
4. *Why do you use 409, 413 and 503?* 409 for conflicts (duplicate file, full team), 413 for files over the limit, 503 when the search process is temporarily unavailable.
5. *What is debouncing?* Waiting about 300 ms after the last keystroke before calling the server, so we don't send a request for every letter.

### 16.2 DataVault Engine (DBMS): owner M3

| Item | Detail |
|---|---|
| **Responsibilities** | ER model and schema, SQL layer, transactions, seed data, DB indexes and query plans, benchmark baselines (`LIKE`, optional FTS5), moderation tables, DB reset and backup commands. Also **DevFlow lead** (SRS, test plan, Git rules, final report) |
| **Deliverables** | ER diagram; `schema.sql`; normalization note; repo functions; seed script (about 300 items); synthetic corpus generator (about 20,000 docs); baseline searchers; transaction-race demo script |
| **Files owned** | `datavault/**` (`schema.sql`, `db.py`, `repos/`, `seed/`, `baselines/`) and the DB commands in `manage.py` |
| **APIs exposed** | Python repo functions: `resources.create()`, `listings.mark_sold()`, `teams.accept_request()`, `jobs.enqueue()`, `jobs.claim()`, `display.get_many(doc_ids)` (batched) |
| **APIs consumed** | Config only, plus DocMind's file hash helper |
| **Concepts** | Section 15.2 |
| **Demo** | ER diagram; `EXPLAIN QUERY PLAN` before and after an index; two simultaneous "Accept" clicks where one wins and one gets 409; job-ledger rows changing status live during an upload |

**Viva questions**
1. *Which normal form and where did you denormalise?* 3NF. Roles have their own table. `tags` stays a text column because it is only used for indexing, never queried relationally, and we documented that trade-off.
2. *Explain ACID with an example.* Accepting a request is all-or-nothing (atomic). `CHECK filled ≤ slots` keeps data valid (consistent). `BEGIN IMMEDIATE` prevents interference (isolated). WAL commit survives a crash (durable).
3. *How do you stop two users taking the last slot?* One write transaction re-checks the free slots inside it. The second request fails the check (and the `CHECK` constraint) and returns 409.
4. *Database index vs inverted index?* A B-tree speeds up exact and range lookups on columns. It cannot find words inside text, so `LIKE '%x%'` scans every row. An inverted index maps each word to its documents.
5. *Why SQLite, and its limits?* Zero setup and full ACID, and WAL lets readers work while one writer writes. It allows only one writer at a time, so we keep transactions short and set a busy timeout. PostgreSQL would be the next step at larger scale.

### 16.3 ProcessCore Engine (Operating Systems): owner M1

| Item | Detail |
|---|---|
| **Responsibilities** | Supervisor and dispatcher, worker loop, indexer process wrapper, search process (P4), ranking process (P5), IPC helpers, heartbeats, restart policy, kill-and-recover demo, concurrency tests, multiprocess benchmark |
| **Deliverables** | `run_all.py`; process table with PIDs; IPC helper module; search and ranking services; `scoring.py` with unit tests using the Section 5 numbers; `/health` data; crash demo script; 1/2/4-worker benchmark |
| **Files owned** | `processcore/**` (`supervisor.py`, `dispatcher.py`, `worker.py`, `indexer_process.py`, `search_service.py`, `ranking_service.py`, `ipc.py`, `heartbeat.py`, `scoring.py`), `run_all.py`, `tests/concurrency/` |
| **APIs exposed** | `search_client.search(q, filters)` (request/reply), `health_status()`, the message contracts in 17.4 |
| **APIs consumed** | DocMind `IndexReader`, `tokenize`, `extract_and_tokenize`, `IndexWriter`; DataVault `jobs.*` |
| **Concepts** | Section 15.3 |
| **Demo** | Show the process table; kill a worker PID and see it respawn; kill the search process and watch "Index recovered: N docs"; show the 1 vs 4 worker benchmark |

**Viva questions**
1. *Why processes and not threads?* Text extraction is CPU-bound, and in standard CPython the GIL prevents threads from running Python code in parallel. Processes also isolate crashes.
2. *Why one pipe per worker instead of one shared queue?* If a consumer is killed while blocked on a shared queue, it can leave the queue's lock held and freeze every other worker. A private pipe isolates the damage.
3. *How do you avoid deadlock?* There is one writer, no process holds more than one lock, all waits have timeouts, and there are no circular waits.
4. *Where is the producer–consumer problem?* The dispatcher produces jobs and workers consume them. The ledger is the buffer, and each worker holds at most one job in flight (a bounded buffer).
5. *What if a process hangs but doesn't die?* Its heartbeat goes stale (more than 5 s), the supervisor kills it and restarts it with backoff. After 5 restarts in a minute it is marked degraded, to stop crash loops.

### 16.4 DocMind Engine (Document Management System): owner M2

| Item | Detail |
|---|---|
| **Responsibilities** | Upload validation and storage, hashing and duplicates, text extraction, tokenizer, spool format, and the custom index library (segments, postings, WAL, manifest, merge, recovery, reader) |
| **Deliverables** | `IndexWriter` / `IndexReader` with tests; on-disk format specification; tokenizer with test table; PDF/DOCX/PPTX/TXT adapters; recovery routine with crash-injection hooks; an index inspector command (`python -m docmind.inspect esp32`) |
| **Files owned** | `docmind/**` (`validate.py`, `storage.py`, `extract/`, `tokenizer.py`, `aliases.json`, `stopwords.txt`, `index/` with `segment.py`, `reader.py`, `writer.py`, `wal.py`, `manifest.py`, `merge.py`, `recovery.py`) |
| **APIs exposed** | `validate_upload`, `store_file`, `extract_text`, `tokenize`, `build_spool_doc`, `IndexWriter.add/delete/flush/merge/recover`, `IndexReader.open/postings/stats` |
| **APIs consumed** | Config only. ProcessCore runs the loops that call these functions. |
| **Concepts** | Section 15.4 |
| **Demo** | Show the inspector printing the `esp32` postings; upload a new resource and see it searchable within about 5 seconds; show the segment folders and manifest; run a crash-injection test and show recovery |

**Viva questions**
1. *What is an inverted index and why is it faster than scanning?* It maps each term to the documents containing it, so lookup cost depends on the number of matches rather than the size of the collection.
2. *How does the tokenizer handle "ESP-32"?* A join rule merges letters, a hyphen and digits into `esp32`. The same function runs at index time and query time.
3. *Why immutable segments and a merge step?* Files are never edited in place, so a crash can't corrupt them and readers need no locks. Merging keeps the number of segments small.
4. *What do BM25's IDF, saturation and length normalisation add over counting matches?* Rare terms count more, repeated mentions help less and less, and long documents aren't unfairly favoured.
5. *How do you detect duplicate uploads?* A SHA-256 hash of the file bytes: identical content gives an identical hash regardless of filename. Near-duplicates are not caught (a stretch feature).

### 16.5 DevFlow Engine (Software Engineering): team-wide, lead M3

| Item | Detail |
|---|---|
| **Responsibilities** | SRS, UML, process (SDLC), Git rules, CI, test plan and execution, defect tracking, documentation, viva pack |
| **Each member's own DevFlow artifact** | **M1:** sequence diagrams (search flow, crash recovery) and the concurrency test suite. **M2:** class/data-structure diagrams (segment format), index unit tests, format spec. **M3:** SRS, ER diagram, test plan, Git/PR rules, final report. **M4:** use-case and activity diagrams, API integration tests, CI workflow, user manual |
| **Files owned** | `docs/**`, `.github/**`, `tests/**` (each member owns the tests for their own engine) |
| **APIs** | Exposes none; consumes all (tests them) |
| **Demo** | Repository history (branches, PRs, tags), green CI, SRS and UML pages, test report (counts, pass rate, coverage), risk register, a simple progress chart |

**Viva questions**
1. *Which SDLC model and why?* Incremental with Agile-lite: a fixed 4-week deadline, a working build at each checkpoint, and technical risk that is best found early.
2. *Functional vs non-functional requirements?* Functional: "a student can upload a resource". Non-functional: measured search latency, recovery after a crash, password security.
3. *Which UML diagrams and why?* Use-case for actors, class for data, sequence for cross-process flows, state for job and request statuses, component/deployment for the processes.
4. *Unit vs integration vs system test, with examples?* Unit: the tokenizer test table. Integration: upload → worker → index → search. System: the full demo script.
5. *How does your Git strategy protect `main`?* Small feature branches, pull requests with a review from another member, CI must pass, and contract files need both owners' approval.

---

## 17. Team Plan for 4 Members (4 Weeks)

### 17.1 Week-by-week timeline and milestones

| Week | M1 (ProcessCore) | M2 (DocMind) | M3 (DataVault + DevFlow lead) | M4 (WebVerse) | Milestone |
|---|---|---|---|---|---|
| **1** (Days 1–7): foundations and walking skeleton | Supervisor with dummy processes, heartbeats, pipe/connection helpers; fake Search and Ranking services | Tokenizer plus tests; segment writer/reader v0 | `schema.sql`, `db.py`, `jobs` repo, seed v0 (30 items); ER diagram; SRS skeleton | FastAPI skeleton, login and roles, search page showing fake JSON | **Day 3: contracts frozen. CP1 (Day 7): walking skeleton**: upload a TXT → job row → worker → indexer → the UI finds it |
| **2** (Days 8–14): real pipeline | Real dispatcher and workers; real Search process on DocMind's reader; BM25F ranking; kill/respawn | PDF/DOCX/PPTX extraction; WAL, manifest, delta flush; hash duplicate check | Repos for resources, listings, teams; accept-request transaction; seed to about 300; batched display query | Resource upload/detail/download/bookmark/report; marketplace pages; grouped results UI with filters | **CP2 (Day 14):** real BM25F search over resources and marketplace, grouped UI, worker crash recovers |
| **3** (Days 15–21): feature-complete and robust | Indexer process recovery, reload protocol, concurrency tests, worker priority, multiprocess benchmark harness | Merge, full crash recovery with fault injection, index inspector | Team join flow APIs, events repo, `LIKE`/FTS5 baselines, 20k synthetic corpus, test plan | Team Finder UI, admin feed, external process P6, UI polish | **CP3 (Day 21): feature freeze and demo-ready.** Full demo run-through #1 |
| **4** (Days 22–28): harden, prove, document | Bug fixes, benchmark runs, concurrency test report | Bug fixes, index format doc, unit test coverage | Final test run, SRS/UML final, report, viva Q&A pack | Bug fixes, user manual, backup demo video | Rehearsals on Days 24, 26, 27. **Day 27: tag `v1.0-demo`.** Day 28 is a buffer |

If the viva is called earlier than Day 28, demo the CP3 build. If it's earlier than Day 21, use the CP2 build and skip the unfinished beats in the demo script.

### 17.2 Task dependencies and the "mock first" rule

| Task | Depends on | Mock used until real one is ready |
|---|---|---|
| Search process (M1) | DocMind `IndexReader` (M2) | `MockIndexReader` with a hard-coded dictionary (the Section 5 ESP32 data) |
| Ranking (M1) | Search's candidate format | Unit tests using the numbers in 5.4 (R-012 = 4.945, E-005 "esp32 workshop" = 6.371) |
| Web UI (M4) | Search reply format | `FakeSearchService` returning the Section 5 sample JSON |
| Worker (M1) | Extraction (M2) | `extract_text()` stub that reads TXT only |
| Indexer process (M1) | `IndexWriter` (M2) | Writer stub that appends to a list |
| DB-backed pages (M4) | DataVault repos (M3) | In-memory repo stubs |
| Benchmarks | Index (M2), baselines and corpus (M3), harness (M1) | Start with the 1k corpus |

Rule: **nobody waits for anyone**. Everyone builds against a mock that follows the frozen contract, and swaps in the real implementation at the checkpoint.

### 17.3 Integration checkpoints

| Checkpoint | Day | Acceptance test (all must pass) |
|---|---|---|
| **CP0** | 3 | `docs/api_contracts.md` and `schema.sql` reviewed and approved by all four; repo runs `pytest` on an empty suite in CI |
| **CP1** | 7 | On the demo laptop: `python run_all.py` starts all processes; uploading `test.txt` makes it findable in the UI; killing a worker respawns it |
| **CP2** | 14 | Real PDF and DOCX uploads become searchable; ESP32 returns Resources and Marketplace groups with real scores; the tokenizer test table passes |
| **CP3** | 21 | All 12 demo-script beats (Section 20) run once end to end; feature freeze |
| **CP4** | 27 | Three clean rehearsals; `v1.0-demo` tagged; backup video recorded |

### 17.4 JSON API contracts

All values below are illustrative. **Standard error format everywhere:** `{"error": {"code": "duplicate_file", "message": "This file was already uploaded."}}`.

**(a) Public HTTP API (browser ↔ Web/API server), owner M4 unless noted**

| Method and path | Auth | Purpose |
|---|---|---|
| `POST /api/auth/register`, `/login`, `/logout` | – | Accounts |
| `GET /api/search?q=&category=&college=&semester=&price_max=&page=` | none | Grouped internal results |
| `GET /api/web?q=` | none | External results (separate call) |
| `POST /api/resources` (multipart) | student | Upload → `201 {"id":45,"doc_id":"R-045","index_state":"queued"}` |
| `GET /api/resources/{id}`, `/download`; `POST /api/resources/{id}/bookmark` | student | View, download, bookmark |
| `POST /api/reports` | student | Report a resource, listing or team post |
| `POST /api/listings`, `PATCH /api/listings/{id}` (edit or `{"status":"sold"}`) | student | Marketplace |
| `POST /api/listings/{id}/contact` | student | Reveal contact details |
| `POST /api/projects`, `POST /api/projects/{id}/requests` | student | Team post, "Request to Join" |
| `PATCH /api/requests/{id}` `{"action":"accept"}` (or `reject`, `withdraw`) | owner or requester | Decide a join request |
| `POST /api/admin/events`, `PATCH /api/admin/events/{id}` `{"status":"published"}` | admin | Publish and unpublish |
| `GET /api/admin/reports`, `PATCH /api/admin/reports/{id}`, `POST /api/admin/commit` | admin | Moderation; "flush index now" for the demo |
| `GET /health` | none | Process status table |

**(b) Internal messages between processes**

*API → Search process (request/reply), owner M1:*
```json
{"type":"search","request_id":"a1f3","q":"ESP32",
 "filters":{"category":null,"college":null,"semester":null,"price_max":null},"top_k":5}
```
Reply (`status` is `ok`, `partial` or `error`):
```json
{"request_id":"a1f3","status":"ok","terms":["esp32"],"took_ms":31,
 "groups":{"R":{"total":5,"items":[{"doc_id":"R-012","score":4.945}]},
           "M":{"total":3,"items":[{"doc_id":"M-007","score":3.819}]},
           "P":{"total":3,"items":[{"doc_id":"P-014","score":2.950}]},
           "E":{"total":3,"items":[{"doc_id":"E-005","score":3.454}]}}}
```
The API then calls DataVault's `display.get_many([...])` to turn IDs into titles, snippets, prices and live team status.

*Search → Ranking process, owner M1:*
```json
{"type":"rank","request_id":"a1f3","terms":["esp32"],"top_k":5,
 "stats":{"R":{"N":60,"avgdl":450},"M":{"N":25,"avgdl":55},"P":{"N":15,"avgdl":90},"E":{"N":20,"avgdl":130}},
 "df":{"R":{"esp32":5},"M":{"esp32":3},"P":{"esp32":3},"E":{"esp32":3}},
 "candidates":[{"doc_id":"R-012","len":520,"state":"open","tf":{"esp32":[1,1,14]}}]}
```
(`tf` order is title, tags, body.) Reply: `{"request_id":"a1f3","groups":{"R":{"total":5,"items":[{"doc_id":"R-012","score":4.945}]}}}`.

*Dispatcher → Worker (pipe), owners M1/M2:*
```json
{"type":"job","job_id":41,"op":"add","doc_type":"R","source_id":45,
 "file_path":"storage/resources/2026/9c1e.pdf",
 "fields":{"title":"Arduino vs ESP32 vs Raspberry Pi – Comparison Notes","tags":"esp32, arduino","description":"..."},
 "facets":{"college":"LCE","semester":5,"subject":"Embedded Systems","date":"2026-09-02"}}
```
Reply: `{"type":"done","job_id":41,"spool":"spool/41.json","state":"extracted"}` or `{"type":"failed","job_id":41,"reason":"no_text_layer","fallback":"metadata_only"}`.

*Spool file written by the worker, read by the indexer, owner M2:*
```json
{"doc_id":"R-045","op":"add","len":300,
 "tf":{"esp32":{"t":1,"g":1,"b":5},"arduino":{"t":1,"g":1,"b":8}},
 "facets":{"college":"LCE","semester":5,"subject":"Embedded Systems","date":"2026-09-02"}}
```
A delete job's spool is just `{"doc_id":"M-023","op":"delete"}`.

*Dispatcher ↔ Indexer, and Indexer → Search:*
```json
{"type":"index","job_id":41,"spool":"spool/41.json"}
{"type":"commit"}
{"type":"indexed","job_ids":[41,42],"manifest_version":7}
{"type":"reload","manifest_version":7}
{"type":"reloaded","manifest_version":7,"docs":121,"ms":85}
```

*API → External process (P6), owner M4:*
```json
{"type":"web","q":"ESP32","max_items":3}
{"status":"ok","items":[{"title":"(video title)","url":"https://...","source":"youtube","thumb":"https://..."}]}
```
`status` is `ok`, `cached` or `fallback`. In fallback mode `items` holds a single "Search YouTube for this" link.

### 17.5 Shared database schema (DDL)

This DDL was loaded into SQLite and checked: it creates all 14 tables, and the key constraints fire (the duplicate pending request is blocked, and over-filling a role fails the `CHECK`). Save it as `datavault/schema.sql`. M3 owns it, and any change needs M3 plus the affected owner's approval.

```sql
PRAGMA foreign_keys = ON;
PRAGMA journal_mode = WAL;

CREATE TABLE colleges (
  id INTEGER PRIMARY KEY,
  name TEXT NOT NULL UNIQUE,
  short_name TEXT NOT NULL UNIQUE
);

CREATE TABLE users (
  id INTEGER PRIMARY KEY,
  name TEXT NOT NULL,
  email TEXT NOT NULL UNIQUE,
  password_hash TEXT NOT NULL,
  role TEXT NOT NULL DEFAULT 'student' CHECK (role IN ('student','admin')),
  college_id INTEGER REFERENCES colleges(id),
  is_active INTEGER NOT NULL DEFAULT 1,
  created_at TEXT NOT NULL DEFAULT (datetime('now'))
);

CREATE TABLE resources (
  id INTEGER PRIMARY KEY,
  uploader_id INTEGER NOT NULL REFERENCES users(id),
  title TEXT NOT NULL,
  description TEXT,
  resource_type TEXT NOT NULL CHECK (resource_type IN
    ('notes','ppt','previous-year-paper','lab-manual','tutorial','project-report')),
  course_code TEXT,
  subject TEXT,
  semester INTEGER CHECK (semester BETWEEN 1 AND 8),
  department TEXT,
  college_id INTEGER NOT NULL REFERENCES colleges(id),
  tags TEXT,                          -- deliberately denormalised (used only for indexing)
  file_path TEXT NOT NULL,
  original_name TEXT NOT NULL,
  size_bytes INTEGER NOT NULL,
  sha256 TEXT NOT NULL UNIQUE,        -- exact-duplicate detection
  index_state TEXT NOT NULL DEFAULT 'queued' CHECK (index_state IN
    ('queued','processing','extracted','indexed','metadata_only','failed')),
  is_hidden INTEGER NOT NULL DEFAULT 0,
  download_count INTEGER NOT NULL DEFAULT 0,
  created_at TEXT NOT NULL DEFAULT (datetime('now'))
);
CREATE INDEX ix_resources_filter ON resources(college_id, semester);

CREATE TABLE bookmarks (
  user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
  resource_id INTEGER NOT NULL REFERENCES resources(id) ON DELETE CASCADE,
  created_at TEXT NOT NULL DEFAULT (datetime('now')),
  PRIMARY KEY (user_id, resource_id)
);

CREATE TABLE listings (
  id INTEGER PRIMARY KEY,
  seller_id INTEGER NOT NULL REFERENCES users(id),
  title TEXT NOT NULL,
  description TEXT,
  category TEXT NOT NULL CHECK (category IN
    ('microcontroller','sensor','module','kit','tool','book','other')),
  condition TEXT NOT NULL CHECK (condition IN ('new','like_new','used')),
  listing_type TEXT NOT NULL DEFAULT 'sell' CHECK (listing_type IN ('sell','exchange','free')),
  price_inr INTEGER NOT NULL DEFAULT 0 CHECK (price_inr >= 0),
  college_id INTEGER NOT NULL REFERENCES colleges(id),
  tags TEXT,
  contact_method TEXT NOT NULL CHECK (contact_method IN ('email','phone','handle')),
  contact_value TEXT NOT NULL,
  photo_path TEXT,
  status TEXT NOT NULL DEFAULT 'active' CHECK (status IN ('active','sold','removed')),
  index_state TEXT NOT NULL DEFAULT 'queued',
  created_at TEXT NOT NULL DEFAULT (datetime('now')),
  updated_at TEXT NOT NULL DEFAULT (datetime('now'))
);
CREATE INDEX ix_listings_status_price ON listings(status, price_inr);

CREATE TABLE contact_events (
  id INTEGER PRIMARY KEY,
  listing_id INTEGER NOT NULL REFERENCES listings(id) ON DELETE CASCADE,
  buyer_id INTEGER NOT NULL REFERENCES users(id),
  created_at TEXT NOT NULL DEFAULT (datetime('now')),
  UNIQUE (listing_id, buyer_id)
);

CREATE TABLE events (                 -- admin-only Events & Tech content
  id INTEGER PRIMARY KEY,
  admin_id INTEGER NOT NULL REFERENCES users(id),
  post_type TEXT NOT NULL CHECK (post_type IN
    ('hackathon','competition','workshop','seminar','opportunity','tech_update','announcement')),
  title TEXT NOT NULL,
  body TEXT NOT NULL,
  event_date TEXT,
  link TEXT,
  tags TEXT,
  status TEXT NOT NULL DEFAULT 'draft' CHECK (status IN ('draft','published','unpublished')),
  published_at TEXT,
  index_state TEXT NOT NULL DEFAULT 'queued'
);

CREATE TABLE team_posts (
  id INTEGER PRIMARY KEY,
  owner_id INTEGER NOT NULL REFERENCES users(id),
  title TEXT NOT NULL,
  description TEXT,
  post_type TEXT NOT NULL CHECK (post_type IN ('project','hackathon')),
  event_id INTEGER REFERENCES events(id),
  team_size INTEGER NOT NULL CHECK (team_size BETWEEN 2 AND 10),
  college_id INTEGER NOT NULL REFERENCES colleges(id),
  tags TEXT,
  join_by TEXT,
  status TEXT NOT NULL DEFAULT 'open' CHECK (status IN ('open','closed','completed')),
  index_state TEXT NOT NULL DEFAULT 'queued',
  created_at TEXT NOT NULL DEFAULT (datetime('now'))
);
CREATE INDEX ix_team_posts_status ON team_posts(status);

CREATE TABLE team_roles (
  id INTEGER PRIMARY KEY,
  post_id INTEGER NOT NULL REFERENCES team_posts(id) ON DELETE CASCADE,
  role_name TEXT NOT NULL,
  skills TEXT,
  slots INTEGER NOT NULL CHECK (slots > 0),
  filled INTEGER NOT NULL DEFAULT 0,
  CHECK (filled >= 0 AND filled <= slots)
);

CREATE TABLE team_members (
  post_id INTEGER NOT NULL REFERENCES team_posts(id) ON DELETE CASCADE,
  user_id INTEGER NOT NULL REFERENCES users(id),
  role_id INTEGER REFERENCES team_roles(id),
  joined_at TEXT NOT NULL DEFAULT (datetime('now')),
  PRIMARY KEY (post_id, user_id)
);

CREATE TABLE join_requests (
  id INTEGER PRIMARY KEY,
  post_id INTEGER NOT NULL REFERENCES team_posts(id) ON DELETE CASCADE,
  role_id INTEGER NOT NULL REFERENCES team_roles(id),
  requester_id INTEGER NOT NULL REFERENCES users(id),
  note TEXT CHECK (length(note) <= 300),
  status TEXT NOT NULL DEFAULT 'pending' CHECK (status IN
    ('pending','accepted','rejected','withdrawn')),
  created_at TEXT NOT NULL DEFAULT (datetime('now')),
  decided_at TEXT
);
CREATE UNIQUE INDEX ux_one_pending_request
  ON join_requests(post_id, requester_id) WHERE status = 'pending';

CREATE TABLE reports (
  id INTEGER PRIMARY KEY,
  reporter_id INTEGER NOT NULL REFERENCES users(id),
  target_type TEXT NOT NULL CHECK (target_type IN ('resource','listing','team_post')),
  target_id INTEGER NOT NULL,
  reason TEXT NOT NULL CHECK (reason IN
    ('inappropriate','duplicate','copyright','wrong_metadata','spam','fake','prohibited')),
  details TEXT,
  status TEXT NOT NULL DEFAULT 'open' CHECK (status IN ('open','dismissed','actioned')),
  created_at TEXT NOT NULL DEFAULT (datetime('now')),
  resolved_by INTEGER REFERENCES users(id)
);

CREATE TABLE index_jobs (             -- durable job ledger: the "queue" survives crashes
  id INTEGER PRIMARY KEY,
  doc_type TEXT NOT NULL CHECK (doc_type IN ('R','M','P','E')),
  source_id INTEGER NOT NULL,
  op TEXT NOT NULL CHECK (op IN ('add','delete')),
  status TEXT NOT NULL DEFAULT 'pending' CHECK (status IN
    ('pending','processing','extracted','indexed','failed')),
  attempts INTEGER NOT NULL DEFAULT 0,
  claimed_by TEXT,
  spool_path TEXT,
  error TEXT,
  created_at TEXT NOT NULL DEFAULT (datetime('now')),
  updated_at TEXT NOT NULL DEFAULT (datetime('now'))
);
CREATE INDEX ix_jobs_status ON index_jobs(status, id);

CREATE TABLE web_cache (
  cache_key TEXT PRIMARY KEY,
  payload TEXT NOT NULL,
  fetched_at TEXT NOT NULL DEFAULT (datetime('now'))
);
```

The `doc_id` used in the index is built from the table: `R-` + resource id, `M-` + listing id, `P-` + team post id, `E-` + event id (zero-padded to 3 digits for display).

VERIFY: SQLite's `busy_timeout` and WAL usage across several processes in the SQLite docs, then set both in `db.py`.

### 17.6 Repository / folder structure

```
campusconnect/
├─ README.md                      run instructions, architecture picture, demo steps
├─ requirements.txt
├─ .env.example                   API key placeholder, secrets key, ports (real .env is git-ignored)
├─ config.py
├─ run_all.py                     starts the supervisor (M1)
├─ manage.py                      init-db, seed, create-admin, benchmark commands
├─ webverse/            (M4)      app.py, routers/, templates/, static/, external/external_process.py
├─ datavault/           (M3)      schema.sql, db.py, repos/, seed/, baselines/
├─ processcore/         (M1)      supervisor.py, dispatcher.py, worker.py, indexer_process.py,
│                                 search_service.py, ranking_service.py, scoring.py, ipc.py, heartbeat.py
├─ docmind/             (M2)      validate.py, storage.py, extract/, tokenizer.py,
│                                 aliases.json, stopwords.txt, index/ (segment, reader, writer,
│                                 wal, manifest, merge, recovery)
├─ tests/                         unit/, integration/, concurrency/, recovery/, quality/, data/
├─ docs/                          srs.md, api_contracts.md, uml/, test_plan.md, viva_notes/
├─ data/                          (git-ignored) campus.db, storage/, spool/, index/
└─ .github/workflows/ci.yml       runs pytest on every pull request
```

### 17.7 Git branching and pull-request rules

| Rule | Detail |
|---|---|
| Branches | `main` is protected and **always demo-able**. Work happens on short-lived branches named `feat/<engine>-<topic>` or `fix/<topic>`. No long-lived `develop` branch. |
| Pull requests | Small (under about 400 changed lines), with a description and a link to the checkpoint task. At least **one review from a different member** (the person who consumes your code, when possible). CI (`pytest`) must be green. Squash-merge. |
| Contract files | Changes to `docs/api_contracts.md`, `datavault/schema.sql` or `docmind/aliases.json` need approval from **both the owner and every consumer**. Use a `CODEOWNERS` file. |
| Cadence | Merge to `main` at least every 2 days. Stand-up daily for 10 minutes: what I did, what I'll do, what blocks me. |
| Commits | Short imperative messages with a prefix (`feat:`, `fix:`, `test:`, `docs:`). |
| Secrets and data | Never commit `.env`, API keys, `data/`, or real personal information. |
| Tags | `cp1`, `cp2`, `cp3`, `v1.0-demo`. |
| Freeze | After Day 21: only bug-fix PRs, and each must mention the bug it fixes. |

### 17.8 Definition of "done"

A task is done only when **all** of these are true:
1. It is merged to `main` through a reviewed pull request with green CI.
2. Unit tests exist for the new logic and pass.
3. It follows the frozen contracts (or the contract was changed with both owners' approval).
4. It handles errors and logs with the `request_id` or `job_id`.
5. There are no hard-coded paths, no leftover `TODO` and no secrets.
6. A short note exists in `docs/` or the README if it changes how to run or use the system.
7. The owner has demonstrated it live to a teammate on the demo laptop.

A **feature** is done when its demo-script beat (Section 20) works. The **project** is done when CP4 passes.

### 17.9 MVP vs stretch

| Area | **MVP (must)** | Stretch (only after CP3) |
|---|---|---|
| Search | Grouped results, BM25F, filters (category, college, semester, price) | Auto-suggest, term highlighting, "did you mean", recency boost for events |
| Index | Custom dictionary and postings, delta segments, merge, WAL, atomic manifest, restart recovery | Variable-byte postings compression, two search processes |
| Processes | Supervisor, 2 workers, indexer, search, ranking, external process, heartbeats and restart | Worker priority, health dashboard page |
| Resource Hub | Upload PDF/DOCX/PPTX/TXT, metadata, hash duplicate check, download, bookmark, report | ZIP support, near-duplicate detection |
| Marketplace | Create, edit, mark sold, contact reveal, report | Auto-expire listings, contact-reveal limits |
| Team Finder | Post, roles, Request to Join, accept and reject, auto-close | Withdraw notifications, skill suggestions |
| Admin | Single admin, publish and unpublish, moderate reports | Login lockout |
| External | 2–3 YouTube results, timeout, cache, fallback | Second provider |
| Benchmark | `LIKE` vs custom index on 1k, 5k and 20k docs, and 1/2/4 workers | FTS5, Elasticsearch, Meilisearch baselines |
| Tokenizer | Rules in 12.2 with light stemmer | Porter stemmer |

### 17.10 Risk register

| ID | Risk | L | I | Mitigation | Owner |
|---|---|:-:|:-:|---|---|
| R1 | Windows "spawn" behaviour or Uvicorn-in-a-child-process problems | H | H | Week 1 spike on the demo OS; `__main__` guards; test weekly on the demo laptop | M1 |
| R2 | SQLite "database is locked" with several processes | M | M | WAL mode, `busy_timeout`, short transactions, retry once | M3 |
| R3 | Poor PDF/DOCX extraction | M | M | Test with 10 real sample files early; `metadata_only` fallback | M2 |
| R4 | Index bug corrupts or hides documents | M | H | Fault-injection tests; `MANIFEST.prev.json`; inspector tool; rebuild-from-DB command as emergency fix | M2 |
| R5 | Integration surprises at checkpoints | H | M | Mocks; frozen contracts; CP1 on Day 7, not later | All |
| R6 | One member gets stuck or is unavailable | M | H | Pair-review every PR; each member documents their engine; the buddy pairs are M1↔M2 and M3↔M4 | M3 |
| R7 | YouTube API problem or quota during the demo | M | L | Cache, pre-warmed demo queries, fallback link | M4 |
| R8 | Benchmark shows little difference on a small corpus | M | M | Use the 20k synthetic corpus; report honest numbers with the 1k/5k/20k curve | M3 |
| R9 | Scope creep | H | M | MVP list; feature freeze Day 21; stretch only after CP3 | M3 |
| R10 | Demo laptop failure | L | H | Second laptop with a copy of the repo and `data/`; recorded backup video | M4 |
| R11 | Copyrighted material in demo data | L | M | Use only files the team wrote or that carry an open licence | M2 |
| R12 | Merge conflicts on shared files | M | L | Ownership by folder; small PRs; contract files reviewed by both sides | M3 |

L = likelihood, I = impact (H/M/L).

### 17.11 Fallback plan if we fall behind

Apply the **cut ladder** in order. Stop cutting as soon as you are back on schedule.

| Step | Trigger | Cut |
|---|---|---|
| 1 | Behind at CP2 | All stretch items; filters reduced to category and college |
| 2 | Still behind | PPTX support (keep PDF, DOCX, TXT) |
| 3 | Still behind | External API → curated fallback links only (the process still exists and demonstrates timeout and fallback) |
| 4 | Behind at CP3 | Automatic merge → a manual "compact" command run by the admin |
| 5 | Still behind | Team Finder decision flow limited to Accept and Reject (drop Withdraw) |
| 6 | Emergency | Binary postings → JSON-lines postings (same design, easier code) |

**Never cut:** the custom on-disk inverted index, the multi-process pipeline (workers, indexer, search, ranking), restart recovery, incremental indexing, the kill-a-worker demo, and the benchmark. These are the theme.

---

## 18. Testing and Validation Plan

### 18.1 Test levels

| Level | What we test | Examples (IDs) | Owner |
|---|---|---|---|
| **Unit** | Single functions | **U1** tokenizer table (below). **U2** BM25F: R-012 must score 4.945 and E-005 for "esp32 workshop" 6.371 (±0.001). **U3** postings pack/unpack round trip. **U4** manifest atomic-replace helper. **U5** join-request state transitions. **U6** file magic-byte validation | Each engine's owner |
| **Integration** | Pieces together | **I1** upload TXT/PDF/DOCX → worker → indexer → search finds it. **I2** delete a listing → it disappears from results. **I3** accepting the last slot closes the post and lowers its rank. **I4** publish an event → searchable; unpublish → gone. **I5** API returns correct groups with DB display data | M4 + M3 |
| **Concurrency** | Parallel behaviour | **C1** 50 parallel searches while 200 documents are indexed: no errors, no partial results. **C2** two workers finishing at once: no duplicate or lost documents. **C3** two simultaneous accepts for the last slot: exactly one succeeds. **C4** search during a manifest switch returns either the old or the new snapshot, never a mix | M1 |
| **Crash recovery** | Fault injection with an environment variable such as `CRASH_AT=<point>` that makes the process exit abruptly at the named point | **K1–K6:** one test per crash point A–F in 12.7. Each restarts the indexer, then checks no documents are lost or duplicated and the index opens. **K7** kill a worker mid-job → job retried once and completed. **K8** kill the search process → restarts and returns the same results as before. **K9** delete `MANIFEST.json` → falls back to `MANIFEST.prev.json` | M2 + M1 |
| **Search quality** | Are the results good? | **Q1** relevance set (below). **Q2** `ESP32`, `esp32` and `esp-32` return identical result sets. **Q3** a sold listing and an unpublished event never appear. **Q4** a closed team ranks below open teams for the same match. **Q5** a document with the term in the title outranks one with it only in the body | M3 + M2 |
| **System / demo** | The whole system, following the Section 20 script | **S1** run the script end to end on the demo laptop, three times | All |
| **Security smoke** | Basic misuse | **X1** an upload with a fake extension is rejected. **X2** `<script>` in a title is escaped in the page. **X3** a student calling `/api/admin/*` gets 403. **X4** an SQL-injection string in a search box causes no error | M4 |

**Tokenizer test table (U1):**

| Input | Expected tokens |
|---|---|
| `ESP32` | `esp32` |
| `ESP-32 Wi-Fi Sensor Node` | `esp32`, `wifi`, `sensor`, `node` |
| `ESP32-CAM Module` | `esp32`, `cam`, `module` |
| `The Design of C++ Programs` | `design`, `cpp`, `program` |
| `Sensors for IoT` | `sensor`, `iot` |
| `CS301 Unit 4` | `cs301`, `unit`, `4` |

### 18.2 Test dataset plan

**Seed dataset (about 300 items)** for the demo and the quality tests:

| Category | Count | Notes |
|---|---:|---|
| Resources | 120 | At least 10 real short files written by the team (PDF, DOCX, PPTX); the rest generated TXT/DOCX from templates. Topics: ESP32, Arduino, DBMS, OS, Python, web development, DSA, and so on |
| Marketplace listings | 90 | Components, kits, books; include sold and removed items |
| Team posts | 50 | Include open, closed and completed; skills such as OpenCV, Flask, Embedded C |
| Events and tech posts | 40 | Include past events, drafts and unpublished posts |

**Deliberately tricky cases** (ten or so, tracked in `tests/data/tricky.md`): `ESP-32`/`ESP32`/`esp32` variants; `ESP32-CAM`; a sold ESP32 listing; a full team; a scanned PDF with no text (must become `metadata_only`); a corrupt PDF (must become `failed` after 3 attempts); a duplicate upload; a very long report (length normalisation); a title-only match vs a body-only match; two documents with nearly equal scores.

**Relevance set for Q1:** write **20 queries** (e.g., `esp32`, `dbms normalization`, `opencv team`, `arduino sensor kit`) and, for each, hand-label 3–8 documents as relevant. Compute **Precision@5**, **Recall@10** and **MRR** (mean reciprocal rank of the first relevant result). Set a target such as "average Precision@5 ≥ 0.8" and report the *actual* number honestly. Change ranking weights only if a test shows a real problem, and record why.

**Synthetic benchmark corpus:** generated by `datavault/seed/synthetic_corpus.py` at 1k, 5k and 20k documents, with a fixed random seed so results can be reproduced. It is used only for performance measurement, not for quality tests.

### 18.3 Reporting

For the final report, keep a table of: number of tests per level, pass/fail, coverage percentage (`pytest-cov`), defects found and fixed, and the Q1 quality numbers. A red test that is understood and documented is better than a hidden one.

---

## 19. Why This Project Fits the Theme "Multi-Process Search Engine with Persistent Index"

The theme has four ideas: a **search engine**, **multiple processes**, an **index**, and **persistence**. Each is a real, testable part of CampusConnect, not a label.

| # | What the theme asks for | How CampusConnect delivers it | Evidence (section · demo beat · test) |
|---|---|---|---|
| 1 | **A search engine**, meaning a full pipeline from raw documents to ranked results | Ingest → extract → tokenize → index → parse query → retrieve → rank → group → display | Sections 11–13 · Beats 2, 3 · I1, Q1–Q5 |
| 2 | **Multiple processes** that cooperate | Seven named processes: supervisor, web/API server, document workers (2–3), single-writer indexer, search process, ranking process, external-search process | 11.1–11.2 · Beats 6, 8 · C1–C4 |
| 3 | **A real inter-process communication design** | Three IPC mechanisms, each chosen for a reason: per-worker pipes, request/reply connections, shared-memory heartbeats. Bulk data moves as files. | 11.3 · Beat 6 · C2 |
| 4 | **An index built by us** | Custom term dictionary, binary postings (`struct` format), per-document table, segments, manifest. No Elasticsearch, Meilisearch or FTS5 in the main path. | 12.1–12.4 · Beat 3 (inspector) · U3 |
| 5 | **Ranking** | BM25F-lite with title/tags/body weights, length normalisation, per-category statistics, and a status factor. Worked numbers are in 5.4 and 12.5. | 5.4, 12.5 · Beat 3 · U2, Q4, Q5 |
| 6 | **Persistence**: the index lives on disk and survives restarts | Segments plus an atomically replaced manifest; the Search process reloads them at start ("Index recovered: N docs") | 12.1, 12.8 · Beat 9 · K8 |
| 7 | **Crash safety**, not just saving to disk | Write-ahead log, temp-then-rename writes, `MANIFEST.prev.json`, idempotent replay, and a crash-point table with a test for each row | 12.7 · Beat 9 (bonus) · K1–K6, K9 |
| 8 | **Incremental updates** | Delta segments flushed every 5 seconds or 20 documents, merged later. Deletes are tombstones. | 12.6 · Beat 7 · I1, I2 |
| 9 | **Concurrency control** between writer and readers | Immutable segments, single writer with a lock file, snapshot switch in readers, one-lock rule, timeouts | 12.9 · — · C1, C4 |
| 10 | **Fault tolerance** of the process set | Supervisor with heartbeats, restart with backoff, crash-loop limit, durable job ledger so a lost job is retried | 11.4–11.5 · Beat 8 · K7 |
| 11 | **A measurable benefit** | Benchmark: full scan vs SQL `LIKE` vs our index at 1k/5k/20k documents, plus 1/2/4-worker indexing time | 12.10 · Beat 11 |
| 12 | **Realistic, mixed data** | Four content types with different lengths and rarity of terms, plus an external source. This forces sensible design choices such as per-category statistics. | 5, 12.5 · Beat 2 |

**Beyond the minimum:** the project combines search with the four other subjects (Web, DBMS, DMS, SE), so one system carries five syllabus areas. See Section 15.

**Honest scope note (say this if asked):** this is a single-machine engine over thousands of documents, not a web-scale crawler. It has no distributed shards and no phrase or semantic search. The theme asks for a multi-process engine with a persistent index, and that is exactly what is built and measured. Section 21 lists what a larger version would add.

---

## 20. Expected Final Demonstration

**Length: about 16 minutes** (a 10-minute version is at the end). **Twelve beats.** Each beat has a presenter, exact actions, what the audience should see, and a fallback if something goes wrong. Times are targets to rehearse against.

### 20.1 Before you start (T-30 minutes)

| Check | Detail |
|---|---|
| Fresh start | `python manage.py init-db`, `python manage.py seed`, `python manage.py create-admin`, then `python run_all.py`. Confirm the "READY" line from the indexer and that `/health` shows all processes green. |
| Accounts | Three logged-in browser profiles: **Student A** (uploader), **Student B** (requester), **Admin**. |
| Screen layout | Left: browser. Right: terminal showing supervisor logs, plus a second terminal for commands. Font large enough for the back row. |
| Prepared files | `esp32_deep_sleep_notes.pdf` for Beat 7, and five small files for Beat 8, all self-made. |
| External API | Pre-warm the cache by searching `ESP32` once. Confirm the key works, or accept fallback mode. |
| Benchmark | Results already in `results/benchmark.csv` plus a chart image. VERIFY in rehearsal how long a live `--quick` run takes. |
| Process IDs | Copy the PIDs (from `/health` or the supervisor's startup table) into a notes window: worker, search, external. |
| Backup | Second laptop with the same repo and `data/`, and a recorded backup video. |

**Numbers on stage will differ from Section 5.** Section 5 uses a small illustrative dataset. The demo dataset (about 300 items) will show different counts and scores. Agree the *actual* expected top results in rehearsal, write them on your cheat sheet, and **read live numbers rather than quoting this document.**

### 20.2 Minute-by-minute script

| Time | Beat · presenter | Actions | What the audience sees / what to say | If it fails |
|---|---|---|---|---|
| **0:00–1:00** | **1. Pitch and architecture** · M3 | Show one slide with the architecture (11.2A/B) and the five engines with owners. Say the one-line pitch (Section 23). | The problem in one sentence, the seven processes, who owns which engine. | None needed. |
| **1:00–2:30** | **2. One search, four categories** · M4 | Type `ESP32`. Scroll the grouped results. Point at the Resources, Marketplace, Projects and Events groups, and the separate Web section. Show that a *Closed* team shows "Team full" and that a sold listing is absent. | "One query, four content types, grouped, plus web suggestions kept separate." | Use a pre-loaded tab with the same query. |
| **2:30–4:00** | **3. Ranking and normalisation** · M2 | Open `/docs` → `GET /api/search` (or the browser network tab) and show `normalized_terms`, `score`, `took_ms`. Search `esp-32`: same results. Run `python -m docmind.inspect esp32` to show the dictionary entry and postings. | Title matches outrank body matches; long documents are normalised; `ESP-32` and `esp32` are the same term; the index is a readable file we built. | Show the inspector output from a saved screenshot. |
| **4:00–4:45** | **4. Filters** · M4 | Set College = SIT and Price ≤ ₹500. Then Category = Marketplace. | Results narrow; scores don't change, because statistics are computed before filtering. | Skip if behind. |
| **4:45–5:45** | **5. Web results and failure isolation** · M4 | Show the 3 web results. Kill the external-search process (PID from notes). Refresh: the web section says "unavailable" while internal results are untouched. The supervisor restarts it. | "External failures can never affect internal search: separate process, timeout, fallback." | If the API misbehaves, fallback mode *is* the demo. |
| **5:45–6:30** | **6. The process map** · M1 | Open `/health` or the supervisor's table. Name the seven processes, their PIDs, and the IPC used between them (11.3). | "Per-worker pipes, request/reply connections, shared-memory heartbeats." | Use the startup table in the terminal. |
| **6:30–8:15** | **7. Adding a resource: incremental indexing** · M2 (M4 uploads) | Search `esp32 deep sleep` → not found. Upload `esp32_deep_sleep_notes.pdf`. Watch the badge go Processing → Ready (about 5 s; press "commit now" if needed). Search again → found. Show the new delta segment folder and the manifest version increment. | "No rebuild: a delta segment was written, the manifest switched atomically, Search reloaded." | Use the admin "commit now" button; if extraction fails, show that a `metadata_only` resource is still findable by title. |
| **8:15–9:45** | **8. Killing a worker** · M1 (M3 shows SQL) | Upload the five prepared files. While they process, kill one worker PID (`taskkill /PID <pid> /F` on Windows, `kill -9 <pid>` on Linux/macOS). Show the supervisor log: worker died → job requeued → worker respawned. All five files become Ready. M3 runs a query on `index_jobs` showing `attempts=2` for the retried job. | "A crashed worker loses nothing: the job ledger is durable, the pipe is private, so the other workers never noticed." | Use the pre-recorded clip of this beat. |
| **9:45–11:30** | **9. Restarting the search service: index recovered** · M1 + M2 | Kill the Search process PID. Show the supervisor restart it and the log line "Index recovered: N docs, M terms, X ms (manifest vN)". Repeat `ESP32`: same results and scores, *including* the resource added in Beat 7. **Bonus (60 s, skip if late):** run `python tests/recovery/demo_crash.py after_segment_rename`, then show the indexer's recovery log. | "The index is on disk, so a restart loses nothing. Even a crash in the middle of writing a segment is repaired from the log." | Use the pre-recorded clip, or run the crash-recovery test that shows the same log lines. |
| **11:30–13:00** | **10. Team Finder transaction and admin publish** · M3 + M4 | As Student B, Request to Join a team with one slot left. As the owner, Accept. The post closes; after a few seconds, search shows it as "Closed" and lower in the group. Run `python tests/concurrency/race_accept.py`: one request succeeds, the other gets 409. As Admin, publish a new event, then find it in the Events group. | "ACID in practice: the accept is one transaction, the last slot can't be taken twice, and the status change flows into ranking." | Skip the admin publish if behind. |
| **13:00–14:45** | **11. Benchmark: with vs without index** · M3 + M1 | Show the chart (full scan vs SQL `LIKE` vs our index at 1k/5k/20k). Run `python manage.py benchmark --quick` live. Then show indexing time for 1, 2 and 4 workers. | "Read the measured numbers aloud. Latency stays low as the collection grows; workers give a speed-up up to the number of CPU cores." Report exactly what was measured, including anything disappointing. | Show the pre-computed chart only. |
| **14:45–16:00** | **12. Engineering evidence and close** · M3, then all | Show the repository (branches, PRs, tags), green CI, test summary, SRS/UML pages, risk register. Read the closing statement (Section 23). Invite questions. | "Five subjects, one system, built and tested by four students." | None needed. |

**Engine coverage check:** WebVerse (beats 2, 4, 5), DataVault (10, 11), ProcessCore (6, 8, 9), DocMind (3, 7), DevFlow (12). Every member presents at least twice.

### 20.3 If you only get 10 minutes

Keep these, in this order, with approximate times: Beat 1 (0:30) → Beat 2 (1:30) → Beat 3 (1:30) → Beat 7 (1:45) → Beat 8 (1:30) → Beat 9 (1:30) → Beat 11 (1:15) → Beat 12 (0:30). Drop Beats 4, 5, 6 and 10, and mention them verbally.

### 20.4 Demo rules

1. Rehearse three times on the demo laptop, once with a stopwatch, once with a teammate breaking something on purpose.
2. Never improvise a command. Keep a printed cheat sheet with the exact commands and PIDs.
3. Say what you will do, do it, say what the audience just saw.
4. If something fails, say so calmly and switch to the fallback. Failures handled well often impress more than perfect runs.
5. Never claim a number you didn't measure.

---

## 21. Scope Boundaries and Future Improvements

### 21.1 In scope vs out of scope

| In scope (built and demonstrated) | Explicitly out of scope |
|---|---|
| Unified grouped search over resources, listings, team posts, admin content | Discussion forums or social feed |
| Custom persistent inverted index with WAL, segments, merge, recovery | Private chat or messaging |
| Multi-process pipeline with supervision and recovery | Online payments, delivery |
| Upload, contact-seller and Request-to-Join flows | Video calls |
| Admin-only publishing of events and tech content | User-generated news |
| 2–3 external web/YouTube recommendations with fallback | OCR of scanned documents |
| Benchmarks, tests and documentation | Distributed or cloud-scale deployment |

### 21.2 Known limitations (be upfront about these)

| Limitation | Why we accept it |
|---|---|
| Single machine, single index writer | Enough for thousands of documents; keeps recovery simple |
| OR semantics for multi-term queries, no phrase search | Phrase search needs positional postings, which is extra design work |
| Light stemmer; `ESP 32` (with a space) is not merged | Simple and explainable; documented in 12.2 |
| One total length used in BM25F ("BM25F-lite") | Simpler, and documented as a deliberate simplification |
| SQLite allows one writer at a time | Short transactions and WAL mode are enough for the demo |
| Scanned PDFs are found by metadata only | OCR is out of scope |
| Supervisor is a single point of failure | Accepted for a mini project; a restart script restores everything |

### 21.3 Future improvements

| Horizon | Improvement | What it would involve |
|---|---|---|
| Near term | Auto-suggest and term highlighting | Prefix lookup in the dictionary; keep snippets with positions |
| Near term | Spelling correction ("did you mean") | Edit-distance search over dictionary terms |
| Near term | Porter stemmer and a larger alias list | Replace the light stemmer; measure quality change |
| Near term | Recency boost for events, click feedback | Extra ranking signals |
| Medium | Phrase queries and proximity | Store term positions in postings |
| Medium | Postings compression | Delta-encode ordinals, variable-byte integers |
| Medium | Semantic (meaning-based) search | Add a second, vector-based retriever and blend it with BM25 |
| Medium | College-verified accounts, notifications | Email verification or campus single sign-on |
| Medium | OCR pipeline for scanned material | An extra worker type |
| Long term | Multiple search processes and index shards | Route queries by shard; merge partial results |
| Long term | PostgreSQL and object storage | Replace SQLite and local files |
| Long term | Mobile app, analytics dashboard | New front ends over the same API |

---

## 22. Top 15 Viva Questions (Whole Project)

**1. What is CampusConnect and what problem does it solve?**
It is a search engine over campus content. One query returns notes, marketplace items, project teams and events from many colleges, grouped in one page. The problem is that these things live in separate places, so students repeat searches and miss opportunities.

**2. Why did you build your own inverted index instead of using Elasticsearch or SQLite FTS5?**
The theme is about how a persistent multi-process index works, so we built the dictionary, postings, segments, WAL and ranking ourselves. Ready-made engines hide those parts. We use `LIKE` (and optionally FTS5) only as benchmark baselines to prove ours works and is fast.

**3. Walk me through what happens when I search "ESP32".**
The browser sends two calls, one for internal results and one for web results. The API server asks the Search process, which normalises the query with the same tokenizer used at indexing time, reads postings from all segments and applies filters. The Ranking process scores candidates with BM25F per category. The API then fetches titles and live status from the database in one batched query, and the page shows the grouped results. The web call is handled by a separate process.

**4. How does your ranking work, and why per-category statistics?**
BM25F-lite: each match is weighted (title 3, tags 2, body 1), repeated matches saturate, long documents are normalised, and rare terms count more. Statistics are per category because a short listing and a long PDF have very different lengths, and a term can be common in one category and rare in another. One global formula would be unfair.

**5. How does the index survive a crash?**
Every change is written to a write-ahead log first. New segments are built under a temporary name and renamed, and the manifest that names the current segments is replaced atomically, which is the single commit point. On restart we delete unfinished files, replay the log after the last committed entry, and continue. Replay is safe to repeat because the newest copy of a document always wins.

**6. How do you add new documents without rebuilding the index?**
New documents go into a small delta segment, flushed every few seconds. The Search process reloads the new manifest and reads all segments, newest first. Later a merge combines segments and removes deleted or outdated copies.

**7. Why multiple processes, which ones, and how do they communicate?**
Text extraction is CPU-heavy, and threads in standard CPython can't run Python code in parallel. Separate processes also contain crashes. We have a supervisor, API server, document workers, a single-writer indexer, search, ranking and external-search processes. Workers use one private pipe each, the query path uses request/reply connections, heartbeats use shared memory, and large data travels as files.

**8. How do you prevent conflicts between the writer and the readers, and how do you avoid deadlock?**
Segments are immutable, so readers never see half-written data. The writer builds new files beside the old ones and commits with one atomic manifest replace, and readers switch to the new snapshot without locks. There is only one writer, no process holds two locks, and every wait has a timeout, so a circular wait can't form.

**9. What happens if each process crashes?**
A worker's job returns to the queue and a replacement is started. If the indexer dies, it recovers from the log and uploads just wait. If Search dies, it restarts and reloads the index from disk. Ranking and the API server are stateless and restart immediately. The external-search process only affects the web section.

**10. How do you keep the database and the index consistent?**
The database is the source of truth and the index is for finding. Every change creates a row in a durable job ledger. Jobs move through pending, processing, extracted and indexed, so after a crash any unfinished job is retried, and repeating a job is harmless. Live details like open team spots are read from the database at display time.

**11. Why is external search a separate process and what if the API fails?**
So a slow or failing third-party API can never delay or break internal search. It has a short timeout, a cache, and a circuit breaker after repeated failures. If it fails or the quota runs out, the section shows a plain "search YouTube" link or "unavailable", and internal results are untouched. VERIFY the quota and caching rules in the official docs before relying on them.

**12. How did you measure the benefit of the index, and are the results honest?**
We compared a full scan, SQL `LIKE` and our index on generated corpora of 1k, 5k and 20k documents, using the same 50 queries and repeated runs on one laptop. We first checked that the methods return the same documents. We also timed indexing with 1, 2 and 4 workers. We report the numbers as measured, including any small differences on the smallest corpus.

**13. How do you handle security, privacy, copyright and moderation?**
Passwords are hashed, admin routes are role-checked, queries are parameterised, and user text is escaped. Uploads are checked by type and size, and duplicates are blocked by hash. Contact details are shown only to logged-in users. Every item has a Report button, and the admin can hide content, which sends a delete to the index. Demo data uses only self-made material, and the upload page carries a terms note.

**14. How did you test the system and manage the project?**
We wrote unit tests (tokenizer, scoring numbers, index format), integration tests (upload to search), concurrency tests, crash-recovery tests that kill processes at chosen points, and search-quality tests using hand-labelled queries. We worked in weekly increments with checkpoints on Days 7, 14 and 21, short Git branches, reviewed pull requests, CI and a risk register.

**15. What are the limitations, and what would you do next?**
It runs on one machine with one index writer, uses OR matching without phrase search, and uses a light stemmer. Scanned PDFs are found by metadata only. Next steps would be phrase search with positional postings, postings compression, spelling correction, semantic search alongside BM25, and index shards for scale.

---

## 23. Final Project Statement

**One-line pitch**

> CampusConnect is a multi-process search engine with a persistent, custom-built inverted index that lets students search notes, components, teams and events across campuses with a single query.

**Viva-ready paragraph**

> CampusConnect is our implementation of the theme "Multi-Process Search Engine with Persistent Index". Students today keep notes, spare components, project teams and opportunities in separate places, so we built one search bar that returns all of them, grouped by category, together with a separate section of external web recommendations. Under the interface, uploaded and posted content flows through a pipeline of cooperating processes: document workers extract and tokenize text, a single-writer indexer stores it in a custom on-disk inverted index made of immutable segments, a write-ahead log and an atomically switched manifest, and separate search and ranking processes answer queries using a BM25-style formula with field weights and per-category statistics. A supervisor restarts any process that dies, and the index recovers after a crash or restart without rebuilding. New content becomes searchable within seconds through delta segments, and we measured the speed benefit of the index against full scans and SQL `LIKE`. The project maps Web Technology to the WebVerse engine, DBMS to DataVault, Operating Systems to ProcessCore, Document Management to DocMind, and Software Engineering to DevFlow, and each of the four team members owns one engine while sharing the engineering practice across the team.

---

*End of document.*
