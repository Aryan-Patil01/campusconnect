"""
webverse/routers/admin.py
--------------------------
Admin-only endpoints (§9.1, §9.2, §9.3, §17.4a).

JSON API routes
---------------
  POST   /api/admin/events              create a new event/tech post (draft)
  GET    /api/admin/events              list all events (any status), newest first
  GET    /api/admin/events/{id}         get one event (any status)
  PATCH  /api/admin/events/{id}         edit draft fields OR change status
  DELETE /api/admin/events/{id}         hard-delete a draft; unpublish+delete if published

  GET    /api/admin/reports             list open moderation reports
  PATCH  /api/admin/reports/{id}        dismiss or action a report

  POST   /api/admin/commit              flush the index immediately (demo convenience)

HTML page routes (no /api prefix)
----------------------------------
  GET  /admin/login                     login form (unauthenticated)
  POST /admin/login                     submit credentials → redirect
  POST /admin/logout                    clear session → redirect
  GET  /admin                           dashboard (list events, redirect to login if not admin)
  GET  /admin/events/new                new-event form
  POST /admin/events/new                submit new event (save draft or publish immediately)
  GET  /admin/events/{id}/edit          edit-event form
  POST /admin/events/{id}/edit          submit edits (update draft)
  POST /admin/events/{id}/publish       publish an event
  POST /admin/events/{id}/unpublish     unpublish an event
  POST /admin/events/{id}/delete        delete an event
  GET  /admin/reports                   moderation queue page

Auth
----
``require_admin`` checks ``request.session["role"] == "admin"``.
It raises 403 (JSON) for API routes; for HTML page routes the caller
redirects to /admin/login instead via the ``_admin_or_redirect`` helper.
"""

from __future__ import annotations

import pathlib

import bcrypt
from fastapi import APIRouter, Depends, Form, HTTPException, Request
from fastapi.responses import HTMLResponse, JSONResponse, RedirectResponse
from fastapi.templating import Jinja2Templates

from datavault.db import get_connection
from datavault.repos import events as ev_repo

router = APIRouter(tags=["admin"])

_TEMPLATES = Jinja2Templates(
    directory=str(pathlib.Path(__file__).resolve().parents[1] / "templates")
)

# Seven post types from §9.2
_POST_TYPES = (
    "hackathon",
    "competition",
    "workshop",
    "seminar",
    "opportunity",
    "tech_update",
    "announcement",
)

_POST_TYPE_LABELS = {
    "hackathon":    "Hackathon",
    "competition":  "Competition",
    "workshop":     "Workshop",
    "seminar":      "Seminar",
    "opportunity":  "Internship / Opportunity",
    "tech_update":  "Tech Update",
    "announcement": "Announcement",
}


# ---------------------------------------------------------------------------
# Auth dependencies
# ---------------------------------------------------------------------------

def require_admin(request: Request) -> int:
    """
    FastAPI dependency: return the admin user's id or raise HTTP 403.

    Used on all /api/admin/* routes.  HTML page routes use _admin_or_redirect
    (below) so the browser is sent to the login page instead of a JSON error.
    """
    role    = request.session.get("role")
    user_id = request.session.get("user_id")
    if role != "admin" or not user_id:
        raise HTTPException(
            status_code=403,
            detail={"code": "forbidden",
                    "message": "Admin access required."},
        )
    return int(user_id)


def _admin_or_redirect(request: Request):
    """
    For HTML page routes: if not logged in as admin, redirect to /admin/login.
    Returns None if the check passes (caller proceeds normally).
    """
    if request.session.get("role") != "admin":
        return RedirectResponse("/admin/login", status_code=303)
    return None


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

def _event_to_api(row: dict) -> dict:
    return {
        "id":           row["id"],
        "doc_id":       f"E-{row['id']:03d}",
        "post_type":    row["post_type"],
        "title":        row["title"],
        "body":         row["body"],
        "event_date":   row.get("event_date"),
        "link":         row.get("link"),
        "tags":         row.get("tags"),
        "status":       row["status"],
        "published_at": row.get("published_at"),
        "index_state":  row.get("index_state"),
    }


def _event_not_found() -> HTTPException:
    return HTTPException(
        status_code=404,
        detail={"code": "not_found", "message": "Event not found."},
    )


# ---------------------------------------------------------------------------
# HTML: login / logout
# ---------------------------------------------------------------------------

@router.get("/admin/login", include_in_schema=False)
async def admin_login_page(request: Request):
    """Render the admin login form."""
    if request.session.get("role") == "admin":
        return RedirectResponse("/admin", status_code=303)
    return _TEMPLATES.TemplateResponse(
        request,
        "admin_login.html",
        {"error": None},
    )


@router.post("/admin/login", include_in_schema=False)
async def admin_login_submit(
    request: Request,
    email:    str = Form(...),
    password: str = Form(...),
):
    """
    Validate credentials.  On success, set session and redirect to /admin.
    On failure, re-render the form with an error message.
    """
    email = email.strip().lower()
    with get_connection() as conn:
        row = conn.execute(
            "SELECT id, name, password_hash, role, is_active "
            "FROM users WHERE email = ?",
            (email,),
        ).fetchone()

    def _fail(msg: str):
        return _TEMPLATES.TemplateResponse(
            request,
            "admin_login.html",
            {"error": msg},
            status_code=401,
        )

    if row is None or row["role"] != "admin":
        return _fail("Invalid email or password.")
    if not row["is_active"]:
        return _fail("This account has been disabled.")
    if not bcrypt.checkpw(password.encode(), row["password_hash"].encode()):
        return _fail("Invalid email or password.")

    request.session["user_id"] = row["id"]
    request.session["role"]    = "admin"
    return RedirectResponse("/admin", status_code=303)


@router.post("/admin/logout", include_in_schema=False)
async def admin_logout(request: Request):
    """Clear session and redirect to login."""
    request.session.clear()
    return RedirectResponse("/admin/login", status_code=303)


# ---------------------------------------------------------------------------
# HTML: dashboard (event list)
# ---------------------------------------------------------------------------

@router.get("/admin", include_in_schema=False)
async def admin_dashboard(request: Request):
    """Admin dashboard — list all events (any status), newest first."""
    redirect = _admin_or_redirect(request)
    if redirect:
        return redirect

    with get_connection() as conn:
        rows = conn.execute(
            "SELECT * FROM events ORDER BY id DESC"
        ).fetchall()
        open_reports = conn.execute(
            "SELECT COUNT(*) FROM reports WHERE status = 'open'"
        ).fetchone()[0]
        total_resources = conn.execute(
            "SELECT COUNT(*) FROM resources WHERE is_hidden = 0"
        ).fetchone()[0]
        total_listings = conn.execute(
            "SELECT COUNT(*) FROM listings WHERE status = 'active'"
        ).fetchone()[0]
        total_projects = conn.execute(
            "SELECT COUNT(*) FROM team_posts WHERE status = 'open'"
        ).fetchone()[0]

    events = [_event_to_api(dict(r)) for r in rows]
    return _TEMPLATES.TemplateResponse(
        request,
        "admin_dashboard.html",
        {
            "events":           events,
            "open_reports":     open_reports,
            "total_resources":  total_resources,
            "total_listings":   total_listings,
            "total_projects":   total_projects,
            "post_type_labels": _POST_TYPE_LABELS,
            "flash":            request.session.pop("flash", None),
        },
    )


# ---------------------------------------------------------------------------
# HTML: create event
# ---------------------------------------------------------------------------

@router.get("/admin/events/new", include_in_schema=False)
async def admin_new_event_page(request: Request):
    """Render the new-event form."""
    redirect = _admin_or_redirect(request)
    if redirect:
        return redirect

    return _TEMPLATES.TemplateResponse(
        request,
        "admin_event_form.html",
        {
            "event":            None,
            "post_types":       _POST_TYPES,
            "post_type_labels": _POST_TYPE_LABELS,
            "errors":           [],
        },
    )


@router.post("/admin/events/new", include_in_schema=False)
async def admin_new_event_submit(
    request:    Request,
    post_type:  str = Form(...),
    title:      str = Form(...),
    body:       str = Form(...),
    event_date: str = Form(""),
    link:       str = Form(""),
    tags:       str = Form(""),
    action:     str = Form("draft"),   # "draft" or "publish"
):
    """Create a new event as draft; optionally publish immediately."""
    redirect = _admin_or_redirect(request)
    if redirect:
        return redirect

    admin_id = int(request.session["user_id"])
    errors = _validate_event_form(post_type, title, body)
    if errors:
        return _TEMPLATES.TemplateResponse(
            request,
            "admin_event_form.html",
            {
                "event":            None,
                "post_types":       _POST_TYPES,
                "post_type_labels": _POST_TYPE_LABELS,
                "errors":           errors,
                "form":             {
                    "post_type":  post_type,
                    "title":      title,
                    "body":       body,
                    "event_date": event_date,
                    "link":       link,
                    "tags":       tags,
                },
            },
            status_code=422,
        )

    with get_connection() as conn:
        ev = ev_repo.create(
            conn,
            admin_id   = admin_id,
            post_type  = post_type,
            title      = title.strip()[:255],
            body       = body.strip(),
            event_date = event_date.strip() or None,
            link       = link.strip()[:500] or None,
            tags       = tags.strip()[:500] or None,
        )
        if action == "publish":
            ev = ev_repo.publish(conn, ev["id"])

    request.session["flash"] = (
        "Event published." if action == "publish" else "Draft saved."
    )
    return RedirectResponse("/admin", status_code=303)


# ---------------------------------------------------------------------------
# HTML: edit event
# ---------------------------------------------------------------------------

@router.get("/admin/events/{event_id}/edit", include_in_schema=False)
async def admin_edit_event_page(request: Request, event_id: int):
    """Render the edit-event form."""
    redirect = _admin_or_redirect(request)
    if redirect:
        return redirect

    with get_connection() as conn:
        ev = ev_repo.get(conn, event_id)
    if ev is None:
        raise _event_not_found()

    return _TEMPLATES.TemplateResponse(
        request,
        "admin_event_form.html",
        {
            "event":            _event_to_api(ev),
            "post_types":       _POST_TYPES,
            "post_type_labels": _POST_TYPE_LABELS,
            "errors":           [],
            "form":             ev,
        },
    )


@router.post("/admin/events/{event_id}/edit", include_in_schema=False)
async def admin_edit_event_submit(
    request:    Request,
    event_id:   int,
    post_type:  str = Form(...),
    title:      str = Form(...),
    body:       str = Form(...),
    event_date: str = Form(""),
    link:       str = Form(""),
    tags:       str = Form(""),
):
    """
    Update a draft event's fields.
    If the event is published/unpublished the caller must unpublish it first.
    """
    redirect = _admin_or_redirect(request)
    if redirect:
        return redirect

    errors = _validate_event_form(post_type, title, body)
    if errors:
        with get_connection() as conn:
            ev = ev_repo.get(conn, event_id)
        return _TEMPLATES.TemplateResponse(
            request,
            "admin_event_form.html",
            {
                "event":            _event_to_api(ev) if ev else None,
                "post_types":       _POST_TYPES,
                "post_type_labels": _POST_TYPE_LABELS,
                "errors":           errors,
                "form":             {
                    "post_type":  post_type,
                    "title":      title,
                    "body":       body,
                    "event_date": event_date,
                    "link":       link,
                    "tags":       tags,
                },
            },
            status_code=422,
        )

    with get_connection() as conn:
        ev = ev_repo.get(conn, event_id)
        if ev is None:
            raise _event_not_found()
        if ev["status"] != "draft":
            request.session["flash"] = (
                "Cannot edit a published event directly. "
                "Unpublish it first, then edit and re-publish."
            )
            return RedirectResponse("/admin", status_code=303)

        ev_repo.update_draft(
            conn, event_id,
            post_type  = post_type,
            title      = title.strip()[:255],
            body       = body.strip(),
            event_date = event_date.strip() or None,
            link       = link.strip()[:500] or None,
            tags       = tags.strip()[:500] or None,
        )

    request.session["flash"] = "Draft updated."
    return RedirectResponse("/admin", status_code=303)


# ---------------------------------------------------------------------------
# HTML: publish / unpublish / delete (POST-only actions from the dashboard)
# ---------------------------------------------------------------------------

@router.post("/admin/events/{event_id}/publish", include_in_schema=False)
async def admin_publish_event(request: Request, event_id: int):
    """Publish an event (draft → published, enqueues index 'add' job)."""
    redirect = _admin_or_redirect(request)
    if redirect:
        return redirect

    with get_connection() as conn:
        ev = ev_repo.get(conn, event_id)
        if ev is None:
            raise _event_not_found()
        ev_repo.publish(conn, event_id)

    request.session["flash"] = f"Event \"{ev['title']}\" published."
    return RedirectResponse("/admin", status_code=303)


@router.post("/admin/events/{event_id}/unpublish", include_in_schema=False)
async def admin_unpublish_event(request: Request, event_id: int):
    """Unpublish an event (published → unpublished, enqueues index 'delete' job)."""
    redirect = _admin_or_redirect(request)
    if redirect:
        return redirect

    with get_connection() as conn:
        ev = ev_repo.get(conn, event_id)
        if ev is None:
            raise _event_not_found()
        ev_repo.unpublish(conn, event_id)

    request.session["flash"] = f"Event \"{ev['title']}\" unpublished."
    return RedirectResponse("/admin", status_code=303)


@router.post("/admin/events/{event_id}/delete", include_in_schema=False)
async def admin_delete_event(request: Request, event_id: int):
    """
    Delete an event.
    If published, unpublish (tombstone) first, then hard-delete the row.
    If draft/unpublished, hard-delete immediately.
    """
    redirect = _admin_or_redirect(request)
    if redirect:
        return redirect

    with get_connection() as conn:
        ev = ev_repo.get(conn, event_id)
        if ev is None:
            raise _event_not_found()
        if ev["status"] == "published":
            # Enqueue tombstone before deleting the row
            ev_repo.unpublish(conn, event_id)
        conn.execute("DELETE FROM events WHERE id = ?", (event_id,))

    request.session["flash"] = f"Event \"{ev['title']}\" deleted."
    return RedirectResponse("/admin", status_code=303)


# ---------------------------------------------------------------------------
# HTML: moderation queue
# ---------------------------------------------------------------------------

@router.get("/admin/reports", include_in_schema=False)
async def admin_reports_page(request: Request):
    """Render the moderation-reports queue."""
    redirect = _admin_or_redirect(request)
    if redirect:
        return redirect

    with get_connection() as conn:
        rows = conn.execute(
            """
            SELECT r.*, u.name AS reporter_name
            FROM reports r
            LEFT JOIN users u ON u.id = r.reporter_id
            WHERE r.status = 'open'
            ORDER BY r.created_at ASC
            """
        ).fetchall()

    reports = [dict(row) for row in rows]
    return _TEMPLATES.TemplateResponse(
        request,
        "admin_reports.html",
        {
            "reports": reports,
            "flash":   request.session.pop("flash", None),
        },
    )


@router.post("/admin/reports/{report_id}/dismiss", include_in_schema=False)
async def admin_dismiss_report(request: Request, report_id: int):
    """Mark a report as dismissed."""
    redirect = _admin_or_redirect(request)
    if redirect:
        return redirect

    admin_id = int(request.session["user_id"])
    with get_connection() as conn:
        conn.execute(
            "UPDATE reports SET status = 'dismissed', resolved_by = ? WHERE id = ?",
            (admin_id, report_id),
        )
    request.session["flash"] = "Report dismissed."
    return RedirectResponse("/admin/reports", status_code=303)


@router.post("/admin/reports/{report_id}/action", include_in_schema=False)
async def admin_action_report(request: Request, report_id: int):
    """
    Action a report: hide the target content (set is_hidden=1 / status='removed')
    and mark the report as actioned.
    """
    redirect = _admin_or_redirect(request)
    if redirect:
        return redirect

    admin_id = int(request.session["user_id"])
    with get_connection() as conn:
        report = conn.execute(
            "SELECT target_type, target_id FROM reports WHERE id = ?",
            (report_id,),
        ).fetchone()
        if report is None:
            request.session["flash"] = "Report not found."
            return RedirectResponse("/admin/reports", status_code=303)

        ttype = report["target_type"]
        tid   = report["target_id"]

        if ttype == "resource":
            conn.execute(
                "UPDATE resources SET is_hidden = 1 WHERE id = ?", (tid,)
            )
        elif ttype == "listing":
            conn.execute(
                "UPDATE listings SET status = 'removed' WHERE id = ?", (tid,)
            )
        elif ttype == "team_post":
            conn.execute(
                "UPDATE team_posts SET status = 'closed' WHERE id = ?", (tid,)
            )

        conn.execute(
            "UPDATE reports SET status = 'actioned', resolved_by = ? WHERE id = ?",
            (admin_id, report_id),
        )

    request.session["flash"] = "Report actioned and content hidden."
    return RedirectResponse("/admin/reports", status_code=303)


# ===========================================================================
# JSON API routes  (prefix /api/admin/*)
# ===========================================================================

# ---------------------------------------------------------------------------
# API: events
# ---------------------------------------------------------------------------

@router.get("/api/admin/events")
async def api_list_events(
    status: str | None = None,
    limit:  int = 50,
    offset: int = 0,
    admin_id: int = Depends(require_admin),
):
    """
    List events (admin view — all statuses).
    Optional ?status=draft|published|unpublished filter.
    """
    with get_connection() as conn:
        if status:
            rows = conn.execute(
                "SELECT * FROM events WHERE status = ? "
                "ORDER BY id DESC LIMIT ? OFFSET ?",
                (status, limit, offset),
            ).fetchall()
        else:
            rows = conn.execute(
                "SELECT * FROM events ORDER BY id DESC LIMIT ? OFFSET ?",
                (limit, offset),
            ).fetchall()

    return {"events": [_event_to_api(dict(r)) for r in rows]}


@router.post("/api/admin/events", status_code=201)
async def api_create_event(
    request:    Request,
    post_type:  str = Form(...),
    title:      str = Form(...),
    body:       str = Form(...),
    event_date: str = Form(""),
    link:       str = Form(""),
    tags:       str = Form(""),
    admin_id: int = Depends(require_admin),
):
    """
    Create a new event as draft (§9.3 step 1).
    Returns 201 {"id": N, "status": "draft"}.
    """
    if post_type not in _POST_TYPES:
        raise HTTPException(
            status_code=422,
            detail={"code": "invalid_post_type",
                    "message": f"post_type must be one of {_POST_TYPES}."},
        )
    if not title.strip():
        raise HTTPException(
            status_code=422,
            detail={"code": "missing_title", "message": "title is required."},
        )
    if not body.strip():
        raise HTTPException(
            status_code=422,
            detail={"code": "missing_body", "message": "body is required."},
        )

    with get_connection() as conn:
        ev = ev_repo.create(
            conn,
            admin_id   = admin_id,
            post_type  = post_type,
            title      = title.strip()[:255],
            body       = body.strip(),
            event_date = event_date.strip() or None,
            link       = link.strip()[:500] or None,
            tags       = tags.strip()[:500] or None,
        )

    return JSONResponse(
        status_code=201,
        content=_event_to_api(ev),
    )


@router.get("/api/admin/events/{event_id}")
async def api_get_event(
    event_id: int,
    admin_id: int = Depends(require_admin),
):
    """Return one event by id (any status)."""
    with get_connection() as conn:
        ev = ev_repo.get(conn, event_id)
    if ev is None:
        raise _event_not_found()
    return _event_to_api(ev)


@router.patch("/api/admin/events/{event_id}")
async def api_update_event(
    request:  Request,
    event_id: int,
    admin_id: int = Depends(require_admin),
):
    """
    Update an event.  Accepts a JSON body with any combination of:
      - Editable draft fields: post_type, title, body, event_date, link, tags
      - Status transition:     {"status": "published" | "unpublished" | "draft"}

    Status rules (§9.3):
      draft → published  : enqueues 'add' index job
      published → unpublished : enqueues 'delete' job (tombstone)
      unpublished → draft : resets status to draft (no index job needed)
    """
    payload = await request.json()

    new_status = payload.pop("status", None)

    with get_connection() as conn:
        ev = ev_repo.get(conn, event_id)
        if ev is None:
            raise _event_not_found()

        # Apply field edits first
        editable_fields = {k: v for k, v in payload.items()
                           if k in ev_repo._UPDATABLE}
        if editable_fields:
            try:
                ev = ev_repo.update_draft(conn, event_id, **editable_fields)
            except ValueError as exc:
                raise HTTPException(status_code=422,
                                    detail={"code": "edit_error",
                                            "message": str(exc)})

        # Apply status transition
        if new_status == "published":
            ev = ev_repo.publish(conn, event_id)
        elif new_status == "unpublished":
            ev = ev_repo.unpublish(conn, event_id)
        elif new_status == "draft":
            conn.execute(
                "UPDATE events SET status = 'draft' WHERE id = ?", (event_id,)
            )
            ev = ev_repo.get(conn, event_id)
        elif new_status is not None:
            raise HTTPException(
                status_code=422,
                detail={"code": "invalid_status",
                        "message": "status must be published, unpublished or draft."},
            )

    return _event_to_api(ev)


@router.delete("/api/admin/events/{event_id}", status_code=204)
async def api_delete_event(
    event_id: int,
    admin_id: int = Depends(require_admin),
):
    """
    Hard-delete an event.  If published, a tombstone 'delete' job is enqueued
    first so the indexer removes it from search results.
    """
    with get_connection() as conn:
        ev = ev_repo.get(conn, event_id)
        if ev is None:
            raise _event_not_found()
        if ev["status"] == "published":
            ev_repo.unpublish(conn, event_id)
        conn.execute("DELETE FROM events WHERE id = ?", (event_id,))


# ---------------------------------------------------------------------------
# API: moderation reports
# ---------------------------------------------------------------------------

@router.get("/api/admin/reports")
async def api_list_reports(
    status: str = "open",
    limit:  int = 50,
    offset: int = 0,
    admin_id: int = Depends(require_admin),
):
    """
    Return moderation reports.  Defaults to open reports only.
    Pass ?status=all to see everything.
    """
    with get_connection() as conn:
        if status == "all":
            rows = conn.execute(
                "SELECT * FROM reports ORDER BY created_at DESC LIMIT ? OFFSET ?",
                (limit, offset),
            ).fetchall()
        else:
            rows = conn.execute(
                "SELECT * FROM reports WHERE status = ? "
                "ORDER BY created_at ASC LIMIT ? OFFSET ?",
                (status, limit, offset),
            ).fetchall()

    return {"reports": [dict(r) for r in rows]}


@router.patch("/api/admin/reports/{report_id}")
async def api_update_report(
    request:   Request,
    report_id: int,
    admin_id:  int = Depends(require_admin),
):
    """
    Resolve a report.  Body: {"action": "dismiss" | "action"}.

    "dismiss": mark report dismissed — content stays visible.
    "action":  hide content and mark report actioned.
    """
    payload = await request.json()
    action  = payload.get("action")
    if action not in ("dismiss", "action"):
        raise HTTPException(
            status_code=422,
            detail={"code": "invalid_action",
                    "message": "action must be 'dismiss' or 'action'."},
        )

    with get_connection() as conn:
        report = conn.execute(
            "SELECT * FROM reports WHERE id = ?", (report_id,)
        ).fetchone()
        if report is None:
            raise HTTPException(
                status_code=404,
                detail={"code": "not_found", "message": "Report not found."},
            )

        new_status = "dismissed" if action == "dismiss" else "actioned"

        if action == "action":
            ttype = report["target_type"]
            tid   = report["target_id"]
            if ttype == "resource":
                conn.execute("UPDATE resources SET is_hidden = 1 WHERE id = ?", (tid,))
            elif ttype == "listing":
                conn.execute("UPDATE listings SET status = 'removed' WHERE id = ?", (tid,))
            elif ttype == "team_post":
                conn.execute("UPDATE team_posts SET status = 'closed' WHERE id = ?", (tid,))

        conn.execute(
            "UPDATE reports SET status = ?, resolved_by = ? WHERE id = ?",
            (new_status, admin_id, report_id),
        )

    return {"id": report_id, "status": new_status}


# ---------------------------------------------------------------------------
# API: force index commit & live system status
# ---------------------------------------------------------------------------

def _probe_tcp(address: tuple[str, int], timeout: float = 0.05) -> bool:
    """Return True if a local IPC listener is accepting connections."""
    import socket
    try:
        with socket.create_connection(address, timeout=timeout):
            return True
    except OSError:
        return False


def _read_index_summary() -> dict:
    """Read manifest metadata and index_jobs ledger counts safely."""
    import json
    import config

    manifest_info = {"manifest_version": 0, "segments": 0}
    manifest_path = pathlib.Path(config.INDEX_DIR) / "MANIFEST.json"
    if manifest_path.exists():
        try:
            data = json.loads(manifest_path.read_text(encoding="utf-8"))
            manifest_info["manifest_version"] = int(data.get("version", 0))
            manifest_info["segments"] = len(data.get("segments", []))
        except Exception:
            pass

    job_counts = {"pending": 0, "processing": 0, "extracted": 0, "indexed": 0, "failed": 0}
    try:
        with get_connection() as conn:
            rows = conn.execute(
                "SELECT status, COUNT(*) AS cnt FROM index_jobs GROUP BY status"
            ).fetchall()
            for r in rows:
                job_counts[r["status"]] = r["cnt"]
    except Exception:
        pass

    return {**manifest_info, "jobs": job_counts}


@router.get("/api/admin/system-status")
async def api_system_status(admin_id: int = Depends(require_admin)):
    """
    Return live multi-process liveness + index/job summary for the Admin UI.
    Reads shared-memory heartbeats when supervised; falls back to TCP listener
    probes when running standalone.
    """
    from processcore import heartbeat, ipc

    hb = heartbeat.get_shared_heartbeats()
    if hb is not None:
        mode = "supervisor"
        processes = heartbeat.health_status(hb)
    else:
        mode = "standalone"
        tcp_probes = {
            "P4 Search":   _probe_tcp(ipc.SERVER_ADDRESS),
            "P5 Ranking":  _probe_tcp(ipc.RANKING_ADDRESS),
            "P6 External": _probe_tcp(ipc.EXTERNAL_ADDRESS),
        }
        processes = heartbeat.health_status(None)
        for proc in processes:
            if proc["name"] == "P1 Web/API":
                proc["alive"] = True
                proc["status"] = "ok"
                proc["last_beat_ms"] = 0
            elif proc["name"] in tcp_probes:
                up = tcp_probes[proc["name"]]
                proc["alive"] = up
                proc["status"] = "ok" if up else "offline"

    return {
        "mode": mode,
        "processes": processes,
        "index": _read_index_summary(),
    }


@router.post("/api/admin/commit")
async def api_commit_index(admin_id: int = Depends(require_admin)):
    """
    Send a {"type":"commit"} IPC message to the indexer process (§17.4b).
    Forces an immediate segment flush — useful during the demo.

    If the indexer control socket is unavailable (e.g. standalone dev mode),
    the call degrades gracefully instead of failing with 500.
    """
    try:
        from processcore.ipc import send_to_indexer
        reply = send_to_indexer({"type": "commit"})
        committed = bool(reply.get("committed", True))
        return {
            "committed":        committed,
            "flushed":          bool(reply.get("flushed", False)),
            "manifest_version": reply.get("manifest_version"),
            "message":          (
                f"Index committed (Manifest v{reply.get('manifest_version', 0)})."
                if committed
                else "Indexer did not acknowledge commit."
            ),
        }
    except Exception:
        return {
            "committed": False,
            "flushed":   False,
            "message":   "Indexer IPC not available; index will flush on its normal schedule.",
        }


# ---------------------------------------------------------------------------
# Validation helper (shared by HTML form routes)
# ---------------------------------------------------------------------------

def _validate_event_form(
    post_type: str,
    title: str,
    body: str,
) -> list[str]:
    errors: list[str] = []
    if post_type not in _POST_TYPES:
        errors.append(f"Invalid post type '{post_type}'.")
    if not title.strip():
        errors.append("Title is required.")
    if not body.strip():
        errors.append("Body text is required.")
    return errors
