"""
webverse/routers/auth.py
------------------------
Authentication endpoints (§9.1, §17.4a):

  Page routes (HTML):
    GET  /login               — student login form
    GET  /register            — student registration form
    GET  /dashboard           — student dashboard (resources, listings, teams, requests)

  API routes (JSON):
    POST /api/auth/register   — student self-registration
    POST /api/auth/login      — email + password → signed session cookie
    POST /api/auth/logout     — clear session

Admin accounts are created only via ``python manage.py create-admin`` (§9.1).
There is no admin registration endpoint.

Session cookie
--------------
On a successful login, ``request.session["user_id"]`` and
``request.session["role"]`` are set.  The SessionMiddleware in app.py signs
the cookie with SECRET_KEY and enforces SESSION_MAX_AGE.
"""

from __future__ import annotations

import pathlib
import sqlite3

import bcrypt
from fastapi import APIRouter, Form, HTTPException, Request
from fastapi.responses import JSONResponse, RedirectResponse
from fastapi.templating import Jinja2Templates

from datavault.db import get_connection

# No prefix: page routes use full paths (/login, /register);
# API routes use full paths (/api/auth/…) — mirrors the pattern in admin.py.
router = APIRouter(tags=["auth"])

# ---------------------------------------------------------------------------
# Templates (page routes only; API routes return JSON)
# ---------------------------------------------------------------------------

_TEMPLATES = Jinja2Templates(
    directory=str(pathlib.Path(__file__).resolve().parents[1] / "templates")
)


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

def _user_by_email(conn, email: str):
    return conn.execute(
        "SELECT id, name, email, password_hash, role, is_active "
        "FROM users WHERE email = ?",
        (email.strip().lower(),),
    ).fetchone()


def _colleges(conn) -> list[dict]:
    """Return all colleges as [{"id": …, "name": …, "short_name": …}]."""
    rows = conn.execute(
        "SELECT id, name, short_name FROM colleges ORDER BY name"
    ).fetchall()
    return [dict(r) for r in rows]


# ---------------------------------------------------------------------------
# Page routes (HTML)  — §16.1 WebVerse
# ---------------------------------------------------------------------------

@router.get("/login", include_in_schema=False)
async def login_page(request: Request):
    """
    Render the student login form.

    If the user is already logged in, redirect them away (students → /search,
    admin → /admin) — mirroring the guard in admin.py admin_login_page.
    """
    role = request.session.get("role")
    if role == "admin":
        return RedirectResponse("/admin", status_code=303)
    if role == "student":
        return RedirectResponse("/search", status_code=303)
    return _TEMPLATES.TemplateResponse(
        "login.html",
        {"request": request},
    )


@router.get("/register", include_in_schema=False)
async def register_page(request: Request):
    """
    Render the student registration form.

    Already-logged-in users are redirected away.  The college list is fetched
    from the DB so the <select> is populated — same pattern as resources.py
    upload_page and listings.py new_listing_page.
    """
    role = request.session.get("role")
    if role == "admin":
        return RedirectResponse("/admin", status_code=303)
    if role == "student":
        return RedirectResponse("/search", status_code=303)
    with get_connection() as conn:
        colleges = _colleges(conn)
    return _TEMPLATES.TemplateResponse(
        "register.html",
        {"request": request, "colleges": colleges},
    )


@router.get("/dashboard", include_in_schema=False)
async def dashboard_page(request: Request):
    """
    Render the student user dashboard (§16.1 WebVerse).

    Shows the logged-in student:
      - Uploaded academic resources
      - Marketplace listings (+ contact request counts)
      - Project & Hackathon teams (posted and joined)
      - Join requests (incoming on owned teams, outgoing to other teams)

    Redirects unauthenticated visitors to /login; redirects admin to /admin.
    """
    user_id = request.session.get("user_id")
    role = request.session.get("role")
    if not user_id:
        return RedirectResponse("/login", status_code=303)
    if role == "admin":
        return RedirectResponse("/admin", status_code=303)

    with get_connection() as conn:
        user_row = conn.execute(
            """
            SELECT u.id, u.name, u.email, u.created_at,
                   c.name AS college_name, c.short_name AS college_short
            FROM users u
            LEFT JOIN colleges c ON c.id = u.college_id
            WHERE u.id = ?
            """,
            (user_id,),
        ).fetchone()

        # 1. Uploaded resources
        resources = [
            dict(r)
            for r in conn.execute(
                """
                SELECT r.id, r.title, r.resource_type, r.course_code, r.subject,
                       r.semester, r.size_bytes, r.download_count, r.index_state,
                       r.is_hidden, r.created_at, c.short_name AS college_name
                FROM resources r
                LEFT JOIN colleges c ON c.id = r.college_id
                WHERE r.uploader_id = ?
                ORDER BY r.created_at DESC
                """,
                (user_id,),
            ).fetchall()
        ]

        # 2. Marketplace listings + contact inquiry counts
        listings = [
            dict(r)
            for r in conn.execute(
                """
                SELECT l.id, l.title, l.category, l.condition, l.listing_type,
                       l.price_inr, l.status, l.created_at,
                       c.short_name AS college_name,
                       (SELECT COUNT(*) FROM contact_events ce WHERE ce.listing_id = l.id) AS contact_count
                FROM listings l
                LEFT JOIN colleges c ON c.id = l.college_id
                WHERE l.seller_id = ?
                ORDER BY l.created_at DESC
                """,
                (user_id,),
            ).fetchall()
        ]

        # 3a. Teams posted / created by student
        teams_posted = [
            dict(r)
            for r in conn.execute(
                """
                SELECT tp.id, tp.title, tp.post_type, tp.team_size, tp.status,
                       tp.created_at, tp.join_by,
                       (SELECT COALESCE(SUM(slots), 0) FROM team_roles tr WHERE tr.post_id = tp.id) AS total_slots,
                       (SELECT COALESCE(SUM(filled), 0) FROM team_roles tr WHERE tr.post_id = tp.id) AS total_filled
                FROM team_posts tp
                WHERE tp.owner_id = ?
                ORDER BY tp.created_at DESC
                """,
                (user_id,),
            ).fetchall()
        ]

        # 3b. Teams joined by student
        teams_joined = [
            dict(r)
            for r in conn.execute(
                """
                SELECT tp.id AS post_id, tp.title, tp.post_type, tp.status,
                       tr.role_name, tm.joined_at, u.name AS owner_name
                FROM team_members tm
                JOIN team_posts tp ON tp.id = tm.post_id
                JOIN team_roles tr ON tr.id = tm.role_id
                JOIN users u ON u.id = tp.owner_id
                WHERE tm.user_id = ? AND tp.owner_id != ?
                ORDER BY tm.joined_at DESC
                """,
                (user_id, user_id),
            ).fetchall()
        ]

        # 4a. Incoming join requests (on teams owned by this student)
        incoming_requests = [
            dict(r)
            for r in conn.execute(
                """
                SELECT jr.id, jr.post_id, tp.title AS post_title, tr.role_name,
                       jr.requester_id, u.name AS requester_name, u.email AS requester_email,
                       jr.note, jr.status, jr.created_at, jr.decided_at
                FROM join_requests jr
                JOIN team_posts tp ON tp.id = jr.post_id
                JOIN team_roles tr ON tr.id = jr.role_id
                JOIN users u ON u.id = jr.requester_id
                WHERE tp.owner_id = ?
                ORDER BY jr.created_at DESC
                """,
                (user_id,),
            ).fetchall()
        ]

        # 4b. Outgoing join requests (submitted by this student to other teams)
        outgoing_requests = [
            dict(r)
            for r in conn.execute(
                """
                SELECT jr.id, jr.post_id, tp.title AS post_title, tr.role_name,
                       tp.owner_id, u.name AS owner_name,
                       jr.note, jr.status, jr.created_at, jr.decided_at
                FROM join_requests jr
                JOIN team_posts tp ON tp.id = jr.post_id
                JOIN team_roles tr ON tr.id = jr.role_id
                JOIN users u ON u.id = tp.owner_id
                WHERE jr.requester_id = ?
                ORDER BY jr.created_at DESC
                """,
                (user_id,),
            ).fetchall()
        ]

    return _TEMPLATES.TemplateResponse(
        "dashboard.html",
        {
            "request": request,
            "user": dict(user_row) if user_row else {"name": request.session.get("user_name", "Student")},
            "resources": resources,
            "listings": listings,
            "teams_posted": teams_posted,
            "teams_joined": teams_joined,
            "incoming_requests": incoming_requests,
            "outgoing_requests": outgoing_requests,
        },
    )


# ---------------------------------------------------------------------------
# POST /api/auth/register  — student only
# ---------------------------------------------------------------------------

@router.post("/api/auth/register", status_code=201)
async def register(
    request: Request,
    name:       str = Form(...),
    email:      str = Form(...),
    password:   str = Form(...),
    college_id: int = Form(...),
):
    """
    Register a new student account.
    Admin accounts are created by ``manage.py create-admin`` only.

    Returns 201 {"id": N, "name": "…", "role": "student"}.
    """
    email = email.strip().lower()
    if len(password) < 8:
        raise HTTPException(
            status_code=422,
            detail={"code": "weak_password",
                    "message": "Password must be at least 8 characters."},
        )

    pw_hash = bcrypt.hashpw(password.encode(), bcrypt.gensalt(rounds=12)).decode()
    try:
        with get_connection() as conn:
            cur = conn.execute(
                "INSERT INTO users (name, email, password_hash, role, college_id) "
                "VALUES (?, ?, ?, 'student', ?)",
                (name.strip()[:100], email[:200], pw_hash, college_id),
            )
            user_id = cur.lastrowid
    except sqlite3.IntegrityError:
        raise HTTPException(
            status_code=409,
            detail={"code": "email_taken",
                    "message": "An account with that email already exists."},
        )

    return JSONResponse(
        status_code=201,
        content={"id": user_id, "name": name.strip(), "role": "student"},
    )


# ---------------------------------------------------------------------------
# POST /api/auth/login
# ---------------------------------------------------------------------------

@router.post("/api/auth/login")
async def login(
    request: Request,
    email:    str = Form(...),
    password: str = Form(...),
):
    """
    Authenticate with email + password.  Sets signed session cookie on success.

    Returns {"id": N, "name": "…", "role": "student"|"admin"}.
    """
    email = email.strip().lower()
    with get_connection() as conn:
        row = _user_by_email(conn, email)

    invalid = HTTPException(
        status_code=401,
        detail={"code": "invalid_credentials",
                "message": "Email or password is incorrect."},
    )
    if row is None:
        raise invalid
    if not row["is_active"]:
        raise HTTPException(
            status_code=403,
            detail={"code": "account_disabled",
                    "message": "This account has been disabled."},
        )
    if not bcrypt.checkpw(password.encode(), row["password_hash"].encode()):
        raise invalid

    request.session["user_id"]   = row["id"]
    request.session["role"]      = row["role"]
    request.session["user_name"] = row["name"]
    return {"id": row["id"], "name": row["name"], "role": row["role"]}


# ---------------------------------------------------------------------------
# POST /api/auth/logout
# ---------------------------------------------------------------------------

@router.post("/api/auth/logout")
async def logout(request: Request):
    """Clear the session cookie."""
    request.session.clear()
    return {"ok": True}
