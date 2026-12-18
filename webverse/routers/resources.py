"""
webverse/routers/resources.py
------------------------------
Resource Hub HTTP endpoints (§6.1, §6.3, §6.4, §17.4a):

  Page routes (HTML):
    GET  /resources/upload        — upload form
    GET  /resources/{id}          — resource detail page (status badge)

  API routes (JSON):
    POST /api/resources           — multipart upload → 201
    GET  /api/resources/{id}      — metadata JSON
    GET  /api/resources/{id}/download  — file download (auth-gated)
    POST /api/resources/{id}/bookmark  — toggle bookmark (auth-gated)
    GET  /api/resources/{id}/index_state — lightweight poll target for the badge
    POST /api/reports             — report a content item

Auth model
----------
All write/download endpoints require an active session (``user_id`` in the
signed cookie set by POST /api/auth/login).  The ``require_login`` dependency
returns the current user_id or raises 401.  GET /api/resources/{id} and the
index_state poll are intentionally public so the status badge works before
the user logs in.
"""

from __future__ import annotations

import pathlib
import sqlite3

from fastapi import APIRouter, Depends, Form, HTTPException, Request, UploadFile, File
from fastapi.responses import FileResponse, JSONResponse
from fastapi.templating import Jinja2Templates

import config
from datavault.db import get_connection
from datavault.repos import resources as res_repo
from docmind.storage import hash_file, store_file, validate_upload

router = APIRouter(tags=["resources"])

_TEMPLATES = Jinja2Templates(
    directory=str(pathlib.Path(__file__).resolve().parents[1] / "templates")
)

# ---------------------------------------------------------------------------
# Auth dependency
# ---------------------------------------------------------------------------

def require_login(request: Request) -> int:
    """
    Return the logged-in user's id from the session cookie, or raise 401.

    The session is set by POST /api/auth/login as::

        request.session["user_id"] = user.id

    This dependency is intentionally minimal — it only checks presence of
    ``user_id`` in the signed session; role checks are done at each endpoint.
    """
    user_id = request.session.get("user_id")
    if not user_id:
        raise HTTPException(
            status_code=401,
            detail={"code": "not_authenticated",
                    "message": "Login required."},
        )
    return int(user_id)


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

def _resource_not_found() -> HTTPException:
    return HTTPException(
        status_code=404,
        detail={"code": "not_found", "message": "Resource not found."},
    )


def _resource_to_api(row: dict) -> dict:
    """Shape a resources row into the API response dict."""
    return {
        "id":            row["id"],
        "doc_id":        f"R-{row['id']:03d}",
        "title":         row["title"],
        "description":   row.get("description"),
        "resource_type": row["resource_type"],
        "course_code":   row.get("course_code"),
        "subject":       row.get("subject"),
        "semester":      row.get("semester"),
        "department":    row.get("department"),
        "college_id":    row.get("college_id"),
        "tags":          row.get("tags"),
        "original_name": row["original_name"],
        "size_bytes":    row["size_bytes"],
        "index_state":   row["index_state"],
        "download_count": row.get("download_count", 0),
        "created_at":    row.get("created_at"),
    }


def _colleges(conn) -> list[dict]:
    """Return all colleges as [{"id": …, "short_name": …, "name": …}]."""
    rows = conn.execute(
        "SELECT id, name, short_name FROM colleges ORDER BY name"
    ).fetchall()
    return [dict(r) for r in rows]


def _college_label(conn, college_id: int | None) -> str | None:
    if not college_id:
        return None
    c = conn.execute(
        "SELECT name, short_name FROM colleges WHERE id = ?", (college_id,)
    ).fetchone()
    if c is None:
        return str(college_id)
    return f"{c['name']} ({c['short_name']})" if c["name"] != c["short_name"] else c["short_name"]


# ---------------------------------------------------------------------------
# Page routes (HTML)
# ---------------------------------------------------------------------------

@router.get("/resources/upload", include_in_schema=False)
async def upload_page(request: Request):
    """Render the resource-upload form."""
    with get_connection() as conn:
        colleges = _colleges(conn)
    return _TEMPLATES.TemplateResponse(
        request,
        "upload.html",
        {"colleges": colleges},
    )


@router.get("/resources/{resource_id}", include_in_schema=False)
async def resource_page(request: Request, resource_id: int):
    """Render the resource detail / status page."""
    current_user_id = request.session.get("user_id")
    is_bookmarked = False
    with get_connection() as conn:
        row = res_repo.get(conn, resource_id)
        if row is None or row.get("is_hidden"):
            raise _resource_not_found()
        college_label = _college_label(conn, row.get("college_id"))
        uploader_row = conn.execute(
            "SELECT name FROM users WHERE id = ?", (row["uploader_id"],)
        ).fetchone()
        uploader_name = uploader_row["name"] if uploader_row else "Student"
        if current_user_id:
            is_bookmarked = bool(
                conn.execute(
                    "SELECT 1 FROM bookmarks WHERE user_id = ? AND resource_id = ?",
                    (int(current_user_id), resource_id),
                ).fetchone()
            )
        related_resources = [
            dict(r)
            for r in conn.execute(
                "SELECT r.id, r.title, r.resource_type, r.semester, r.download_count, c.short_name AS college "
                "FROM resources r LEFT JOIN colleges c ON c.id = r.college_id "
                "WHERE r.is_hidden = 0 AND r.id != ? AND (r.resource_type = ? OR r.college_id = ?) "
                "ORDER BY (r.resource_type = ?) DESC, r.download_count DESC LIMIT 4",
                (resource_id, row["resource_type"], row.get("college_id"), row["resource_type"]),
            ).fetchall()
        ]
    return _TEMPLATES.TemplateResponse(
        request,
        "resource.html",
        {
            "resource":          _resource_to_api(row),
            "college_label":     college_label,
            "uploader_name":     uploader_name,
            "is_bookmarked":     is_bookmarked,
            "related_resources": related_resources,
        },
    )


# ---------------------------------------------------------------------------
# API: upload
# ---------------------------------------------------------------------------

@router.post("/api/resources", status_code=201)
async def upload_resource(
    request: Request,
    title: str         = Form(...),
    resource_type: str = Form(...),
    description: str   = Form(""),
    course_code: str   = Form(""),
    subject: str       = Form(""),
    semester: str      = Form(""),
    department: str    = Form(""),
    college_id: int    = Form(...),
    tags: str          = Form(""),
    file: UploadFile   = File(...),
    user_id: int       = Depends(require_login),
):
    """
    Multipart upload of an academic resource (§6.3 steps 1–4).

    Steps performed:
      1. Validate extension, size, magic bytes (docmind.storage).
      2. SHA-256 hash the bytes; reject if already uploaded (§6.3 step 2).
      3. Store file at data/storage/resources/<year>/<uuid>.<ext> (§6.3 step 3).
      4. Insert resources row + index_jobs row in one transaction (§6.3 step 4).

    Returns 201 {"id": N, "doc_id": "R-N", "index_state": "queued"}.
    """
    # ── Read file into memory (enforce 20 MB limit in read) ─────────────────
    raw = await file.read(config.MAX_UPLOAD_BYTES + 1)

    # ── Step 1: validate ─────────────────────────────────────────────────────
    try:
        validate_upload(raw, file.filename or "upload")
    except ValueError as exc:
        raise HTTPException(
            status_code=422,
            detail={"code": "invalid_file", "message": str(exc)},
        )

    # ── Step 2: duplicate detection ──────────────────────────────────────────
    sha = hash_file(raw)
    with get_connection() as conn:
        existing = conn.execute(
            "SELECT id FROM resources WHERE sha256 = ?", (sha,)
        ).fetchone()
    if existing:
        raise HTTPException(
            status_code=409,
            detail={"code": "duplicate_file",
                    "message": "This file was already uploaded."},
        )

    # ── Step 3: store file ───────────────────────────────────────────────────
    ext = pathlib.Path(file.filename or "upload").suffix.lstrip(".").lower()
    rel_path = store_file(raw, ext)          # returns relative path

    # ── Step 4: DB transaction ───────────────────────────────────────────────
    try:
        with get_connection() as conn:
            row = res_repo.create(
                conn,
                uploader_id   = user_id,
                title         = title.strip()[:150],
                description   = description.strip()[:1000] or None,
                resource_type = resource_type,
                course_code   = course_code.strip()[:50] or None,
                subject       = subject.strip()[:100] or None,
                semester      = int(semester) if semester.strip() else None,
                department    = department.strip()[:100] or None,
                college_id    = college_id,
                tags          = tags.strip()[:500] or None,
                file_path     = str(rel_path),
                original_name = file.filename or "upload",
                size_bytes    = len(raw),
                sha256        = sha,
            )
    except sqlite3.IntegrityError as exc:
        # Race: another upload with the same hash committed between our check and insert
        raise HTTPException(
            status_code=409,
            detail={"code": "duplicate_file",
                    "message": "This file was already uploaded."},
        ) from exc

    return JSONResponse(
        status_code=201,
        content={
            "id":          row["id"],
            "doc_id":      f"R-{row['id']:03d}",
            "index_state": row["index_state"],
        },
    )


# ---------------------------------------------------------------------------
# API: get metadata
# ---------------------------------------------------------------------------

@router.get("/api/resources/{resource_id}")
async def get_resource(resource_id: int):
    """
    Return full metadata for a single resource (§17.4a).
    Public — no auth required so search-result cards can link here.
    Hidden resources return 404.
    """
    with get_connection() as conn:
        row = res_repo.get(conn, resource_id)
    if row is None or row.get("is_hidden"):
        raise _resource_not_found()
    return _resource_to_api(row)


# ---------------------------------------------------------------------------
# API: index_state poll (lightweight; called every 2 s by the status badge)
# ---------------------------------------------------------------------------

@router.get("/api/resources/{resource_id}/index_state")
async def get_index_state(resource_id: int):
    """
    Return just {index_state} for the status-badge poller (§6.3 step 7).
    Public — no auth so the badge works on the page immediately after upload.
    """
    with get_connection() as conn:
        row = conn.execute(
            "SELECT index_state FROM resources WHERE id = ? AND is_hidden = 0",
            (resource_id,),
        ).fetchone()
    if row is None:
        raise _resource_not_found()
    return {"index_state": row["index_state"]}


# ---------------------------------------------------------------------------
# API: download (auth-gated; increments download_count)
# ---------------------------------------------------------------------------

@router.get("/api/resources/{resource_id}/download")
async def download_resource(
    resource_id: int,
    user_id: int = Depends(require_login),
):
    """
    Serve the resource file through an authenticated endpoint (§6.4).
    The user's filename is never used as the storage path, but it is
    restored as the Content-Disposition filename.
    """
    with get_connection() as conn:
        row = res_repo.get(conn, resource_id)
        if row is None or row.get("is_hidden"):
            raise _resource_not_found()
        # Resolve the absolute path before incrementing so a missing file
        # returns a clear 404 rather than a silent increment.
        abs_path = (config.ROOT / row["file_path"]).resolve()
        if not abs_path.exists():
            raise HTTPException(
                status_code=404,
                detail={"code": "file_missing",
                        "message": "The file is no longer on disk."},
            )
        res_repo.increment_download(conn, resource_id)

    return FileResponse(
        path=str(abs_path),
        filename=row["original_name"],
        media_type="application/octet-stream",
    )


# ---------------------------------------------------------------------------
# API: bookmark toggle
# ---------------------------------------------------------------------------

@router.post("/api/resources/{resource_id}/bookmark")
async def bookmark_resource(
    resource_id: int,
    user_id: int = Depends(require_login),
):
    """
    Toggle a bookmark for the requesting user (§6.4).
    POST adds the bookmark if absent; removes it if already present.
    Returns {"bookmarked": true|false}.
    """
    with get_connection() as conn:
        row = res_repo.get(conn, resource_id)
        if row is None or row.get("is_hidden"):
            raise _resource_not_found()

        existing = conn.execute(
            "SELECT 1 FROM bookmarks WHERE user_id = ? AND resource_id = ?",
            (user_id, resource_id),
        ).fetchone()

        if existing:
            res_repo.remove_bookmark(conn, user_id, resource_id)
            bookmarked = False
        else:
            res_repo.add_bookmark(conn, user_id, resource_id)
            bookmarked = True

    return {"bookmarked": bookmarked}


# ---------------------------------------------------------------------------
# API: report
# ---------------------------------------------------------------------------

_VALID_TARGET_TYPES = frozenset(("resource", "listing", "team_post"))
_VALID_REASONS = frozenset((
    "inappropriate", "duplicate", "copyright",
    "wrong_metadata", "spam", "fake", "prohibited",
))


@router.post("/api/reports", status_code=201)
async def create_report(
    request: Request,
    target_type: str = Form(...),
    target_id: int   = Form(...),
    reason: str      = Form(...),
    details: str     = Form(""),
    user_id: int     = Depends(require_login),
):
    """
    Report a resource, listing or team_post (§17.4a, §6.4).
    Reason enum: inappropriate | duplicate | copyright | wrong_metadata |
                 spam | fake | prohibited
    """
    if target_type not in _VALID_TARGET_TYPES:
        raise HTTPException(
            status_code=422,
            detail={"code": "invalid_target_type",
                    "message": f"target_type must be one of {sorted(_VALID_TARGET_TYPES)}."},
        )
    if reason not in _VALID_REASONS:
        raise HTTPException(
            status_code=422,
            detail={"code": "invalid_reason",
                    "message": f"reason must be one of {sorted(_VALID_REASONS)}."},
        )

    with get_connection() as conn:
        cur = conn.execute(
            """
            INSERT INTO reports
                (reporter_id, target_type, target_id, reason, details)
            VALUES (?, ?, ?, ?, ?)
            """,
            (user_id, target_type, target_id, reason,
             details.strip()[:500] or None),
        )
        report_id = cur.lastrowid

    return JSONResponse(
        status_code=201,
        content={"id": report_id, "status": "open"},
    )
