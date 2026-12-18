"""
webverse/routers/projects.py
-----------------------------
Project & Hackathon Team Finder endpoints (§17.4a, §8.2, §16.1):

  Page routes (HTML):
    GET  /projects/new          — create team-post form
    GET  /projects/{id}         — team post detail page

  API routes (JSON):
    POST  /api/projects                     create a team post
    POST  /api/projects/{id}/requests       "Request to Join"
    PATCH /api/requests/{id}               {"action":"accept"|"reject"|"withdraw"}

Auth model
----------
- POST /api/projects and POST /api/projects/{id}/requests require a logged-in
  student (user_id in session cookie set by POST /api/auth/login).
- PATCH /api/requests/{id}:
    accept  → only the post owner may accept
    reject  → only the post owner may reject
    withdraw → only the original requester may withdraw

§8.2 critical-path note
-----------------------
accept_request() runs BEGIN IMMEDIATE so that the slot check and the INSERT
are atomic.  If two owners click Accept for the last slot simultaneously,
the second write will find filled >= slots inside the same transaction and
raise ValueError → 409.  This is the viva demo from §16.2 Q3.
"""

from __future__ import annotations

import pathlib
import sqlite3

from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi.responses import JSONResponse, RedirectResponse
from fastapi.templating import Jinja2Templates

from datavault.db import get_connection
from datavault.repos import teams as teams_repo

# No global prefix: page routes (/projects/…) and API routes (/api/projects/…)
# share this router — same pattern as admin.py.
router = APIRouter(tags=["projects"])

# ---------------------------------------------------------------------------
# Templates (page routes only)  — mirrors listings.py _TEMPLATES setup
# ---------------------------------------------------------------------------

_TEMPLATES = Jinja2Templates(
    directory=str(pathlib.Path(__file__).resolve().parents[1] / "templates")
)


# ---------------------------------------------------------------------------
# Helpers shared by page routes
# ---------------------------------------------------------------------------

def _colleges(conn) -> list[dict]:
    """Return [{id, name, short_name}] — same helper used in listings.py."""
    rows = conn.execute(
        "SELECT id, name, short_name FROM colleges ORDER BY name"
    ).fetchall()
    return [dict(r) for r in rows]


def _not_found() -> HTTPException:
    return HTTPException(
        status_code=404,
        detail={"code": "not_found", "message": "Team post not found."},
    )


# ---------------------------------------------------------------------------
# Page routes (HTML)  — §16.1 WebVerse
# ---------------------------------------------------------------------------

@router.get("/projects/new", include_in_schema=False)
async def new_project_page(request: Request):
    """
    Render the create-team-post form.

    Mirrors listings.py new_listing_page: fetches college list, passes it
    to the template, no auth gate at the page level (the POST API is gated).
    """
    with get_connection() as conn:
        colleges = _colleges(conn)
    return _TEMPLATES.TemplateResponse(
        request,
        "project_new.html",
        {"colleges": colleges},
    )


@router.get("/projects/{project_id}", include_in_schema=False)
async def project_page(request: Request, project_id: int):
    """
    Render the team post detail page.

    Passes the post dict (including roles[]) and the pending join_requests
    list to the template.  The template decides what to show based on
    session state (owner vs member vs guest).
    """
    current_user_id = request.session.get("user_id")
    college_label = None
    with get_connection() as conn:
        post = teams_repo.get_post(conn, project_id)
        if post is None or post.get("status") == "removed":
            raise _not_found()
        # Fetch pending requests so the owner can accept/reject them
        join_requests = teams_repo.list_requests_for_post(conn, project_id)
        owner_row = conn.execute(
            "SELECT name FROM users WHERE id = ?", (post["owner_id"],)
        ).fetchone()
        owner_name = owner_row["name"] if owner_row else "Team Lead"
        req_ids = sorted({int(jr["requester_id"]) for jr in join_requests})
        req_users = {}
        if req_ids:
            placeholders = ",".join("?" * len(req_ids))
            req_users = {
                r["id"]: dict(r)
                for r in conn.execute(
                    f"SELECT id, name, email FROM users WHERE id IN ({placeholders})",
                    req_ids,
                ).fetchall()
            }
        for jr in join_requests:
            u = req_users.get(jr["requester_id"], {})
            jr["requester_name"] = u.get("name", f"Student #{jr['requester_id']}")
            jr["requester_email"] = u.get("email", "")
        if post.get("college_id"):
            c = conn.execute(
                "SELECT name, short_name FROM colleges WHERE id = ?",
                (post["college_id"],),
            ).fetchone()
            if c is not None:
                college_label = (
                    f"{c['name']} ({c['short_name']})"
                    if c["name"] != c["short_name"]
                    else c["short_name"]
                )

    return _TEMPLATES.TemplateResponse(
        request,
        "project.html",
        {
            "post":            post,
            "join_requests":   join_requests,
            "owner_id":        post["owner_id"],
            "owner_name":      owner_name,
            "current_user_id": int(current_user_id) if current_user_id else None,
            "college_label":   college_label,
        },
    )


# ---------------------------------------------------------------------------
# Auth dependency (mirrors webverse/routers/resources.py)
# ---------------------------------------------------------------------------

def _require_login(request: Request) -> int:
    user_id = request.session.get("user_id")
    if not user_id:
        raise HTTPException(
            status_code=401,
            detail={"code": "not_authenticated", "message": "Login required."},
        )
    return int(user_id)


# ---------------------------------------------------------------------------
# POST /api/projects — create a team post
# ---------------------------------------------------------------------------

@router.post("/api/projects", status_code=201)
async def create_project(
    request: Request,
    user_id: int = Depends(_require_login),
):
    """
    Create a new project / hackathon team post (§17.4a).

    Expected JSON body:
        {
          "title": str,
          "description": str | null,
          "post_type": "project" | "hackathon",
          "college_id": int,
          "team_size": int,
          "tags": str | null,
          "join_by": str | null,       # ISO date string
          "event_id": int | null,
          "roles": [{"role_name": str, "skills": str|null, "slots": int}, ...]
        }

    Returns 201 {"id": N, "status": "open", ...}.
    """
    body = await request.json()

    title       = str(body.get("title", "")).strip()[:150]
    description = (body.get("description") or "").strip()[:1000] or None
    post_type   = str(body.get("post_type", ""))
    college_id  = int(body.get("college_id", 0))
    team_size   = int(body.get("team_size", 0))
    tags        = (body.get("tags") or "").strip()[:500] or None
    join_by     = body.get("join_by") or None
    event_id    = body.get("event_id") or None
    roles       = list(body.get("roles") or [])

    if not title:
        raise HTTPException(status_code=422, detail={"code": "missing_title",
                                                      "message": "title is required."})
    if post_type not in ("project", "hackathon"):
        raise HTTPException(status_code=422, detail={"code": "invalid_post_type",
                                                      "message": "post_type must be 'project' or 'hackathon'."})
    if team_size < 2 or team_size > 10:
        raise HTTPException(status_code=422, detail={"code": "invalid_team_size",
                                                      "message": "team_size must be between 2 and 10."})
    if not roles:
        raise HTTPException(status_code=422, detail={"code": "missing_roles",
                                                      "message": "At least one role is required."})

    try:
        with get_connection() as conn:
            post = teams_repo.create_post(
                conn,
                owner_id    = user_id,
                title       = title,
                description = description,
                post_type   = post_type,
                college_id  = college_id,
                team_size   = team_size,
                tags        = tags,
                join_by     = join_by,
                event_id    = event_id,
                roles       = roles,
            )
    except sqlite3.IntegrityError as exc:
        raise HTTPException(
            status_code=422,
            detail={"code": "integrity_error", "message": str(exc)},
        )

    return JSONResponse(status_code=201, content=post)


# ---------------------------------------------------------------------------
# POST /api/projects/{post_id}/requests — "Request to Join"
# ---------------------------------------------------------------------------

@router.post("/api/projects/{post_id}/requests", status_code=201)
async def request_to_join(
    post_id: int,
    request: Request,
    user_id: int = Depends(_require_login),
):
    """
    Submit a "Request to Join" for a team post (§17.4a, §8.2).

    Expected JSON body:
        {"role_id": int, "note": str | null}

    Returns 409 if a pending request already exists for this (user, post).
    Returns 409 if the target role is already full.
    Returns 404 if the post or role does not exist.
    Returns 409 if the post is not open.
    """
    body    = await request.json()
    role_id = int(body.get("role_id", 0))
    note    = (body.get("note") or "").strip()[:300] or None

    with get_connection() as conn:
        post = teams_repo.get_post(conn, post_id)
        if post is None:
            raise HTTPException(status_code=404, detail={"code": "not_found",
                                                          "message": "Team post not found."})
        if post["status"] != "open":
            raise HTTPException(status_code=409, detail={"code": "post_not_open",
                                                          "message": "This team post is not accepting requests."})
        if user_id == post["owner_id"]:
            raise HTTPException(status_code=409, detail={"code": "self_request",
                                                          "message": "You cannot request to join your own post."})

        try:
            req = teams_repo.create_join_request(
                conn,
                post_id      = post_id,
                role_id      = role_id,
                requester_id = user_id,
                note         = note,
            )
        except sqlite3.IntegrityError:
            raise HTTPException(
                status_code=409,
                detail={"code": "duplicate_request",
                        "message": "You already have a pending request for this post."},
            )

    return JSONResponse(status_code=201, content=req)


# ---------------------------------------------------------------------------
# PATCH /api/requests/{request_id} — accept / reject / withdraw
# ---------------------------------------------------------------------------

@router.patch("/api/requests/{request_id}")
async def decide_request(
    request_id: int,
    request: Request,
    user_id: int = Depends(_require_login),
):
    """
    Accept, reject, or withdraw a join request (§17.4a, §8.2).

    Body: {"action": "accept" | "reject" | "withdraw"}

    Authorization:
      accept  → the post owner only
      reject  → the post owner only
      withdraw → the original requester only

    Returns 404 if the request does not exist.
    Returns 403 if the caller is not authorized for the given action.
    Returns 409 if:
      - The request is not pending.
      - accept: the role has no free slots (race — §8.2 critical transaction).
      - accept: the post is no longer open.
    """
    body   = await request.json()
    action = str(body.get("action", "")).lower()

    if action not in ("accept", "reject", "withdraw"):
        raise HTTPException(
            status_code=422,
            detail={"code": "invalid_action",
                    "message": "action must be 'accept', 'reject', or 'withdraw'."},
        )

    with get_connection() as conn:
        req = teams_repo.get_join_request(conn, request_id)
        if req is None:
            raise HTTPException(
                status_code=404,
                detail={"code": "not_found", "message": "Join request not found."},
            )

        # Fetch the post to check ownership
        post = teams_repo.get_post(conn, req["post_id"])
        if post is None:
            raise HTTPException(
                status_code=404,
                detail={"code": "not_found", "message": "Team post not found."},
            )

        # Authorization
        if action in ("accept", "reject"):
            if user_id != post["owner_id"]:
                raise HTTPException(
                    status_code=403,
                    detail={"code": "forbidden",
                            "message": "Only the post owner can accept or reject requests."},
                )
        else:  # withdraw
            if user_id != req["requester_id"]:
                raise HTTPException(
                    status_code=403,
                    detail={"code": "forbidden",
                            "message": "Only the requester can withdraw their own request."},
                )

        # Execute the action
        try:
            if action == "accept":
                # §8.2: BEGIN IMMEDIATE inside accept_request() prevents the
                # "two accepts for the last slot" race condition.
                updated = teams_repo.accept_request(conn, request_id)
                return updated

            elif action == "reject":
                teams_repo.reject_request(conn, request_id)
                return teams_repo.get_join_request(conn, request_id)

            else:  # withdraw
                teams_repo.withdraw_request(conn, request_id)
                return teams_repo.get_join_request(conn, request_id)

        except ValueError as exc:
            raise HTTPException(
                status_code=409,
                detail={"code": "conflict", "message": str(exc)},
            )
