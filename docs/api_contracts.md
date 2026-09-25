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
