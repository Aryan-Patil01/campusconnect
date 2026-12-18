"""
webverse/routers/listings.py
-----------------------------
Student Marketplace endpoints (§7.1, §7.2, §17.4a):

  Page routes (HTML):
    GET  /listings/new             — create-listing form
    GET  /listings/{id}            — listing detail page

  API routes (JSON):
    POST  /api/listings            — create → 201 {"id", "doc_id", "index_state"}
    PATCH /api/listings/{id}       — edit fields  OR  {"status":"sold"}
    POST  /api/listings/{id}/contact — reveal contact details (§7.2)

§7.2 contact-seller flow enforced here:
  - Listing must be 'active'.
  - Buyer must not be the seller.
  - Logs contact_events row (idempotent via UNIQUE constraint).
  - Returns seller contact details + suggested message.

Marking sold (PATCH …{"status":"sold"}):
  - Calls listings.mark_sold() which sets status='sold' AND enqueues a
    'delete' index job in one transaction — the tombstone step that made
    M-023 disappear in §5.2.

Editing any other field:
  - Calls listings.update() which re-enqueues an 'add' job so the new
    version shadows the old one in the index.

Photo uploads:
  - Optional single image ≤ 2 MB.
  - Validated (extension + size) and stored under
    data/storage/listings/<year>/<uuid>.<ext>.
  - Never exposed as a public path; served through /api/listings/{id}/photo.

Auth: all write endpoints require a logged-in session (user_id in the
signed cookie). The detail page and GET photo are public.
"""

from __future__ import annotations

import pathlib
import sqlite3
from datetime import datetime, timezone

from fastapi import (
    APIRouter, Depends, File, Form, HTTPException,
    Request, UploadFile,
)
from fastapi.responses import FileResponse, JSONResponse
from fastapi.templating import Jinja2Templates

import config
from datavault.db import get_connection
from datavault.repos import listings as lst_repo

# Re-use the same auth dependency defined in resources.py so the session
# contract stays in one place.
from webverse.routers.resources import require_login

router = APIRouter(tags=["listings"])

_TEMPLATES = Jinja2Templates(
    directory=str(pathlib.Path(__file__).resolve().parents[1] / "templates")
)

# ---------------------------------------------------------------------------
# Limits
# ---------------------------------------------------------------------------

_MAX_PHOTO_BYTES = 2 * 1024 * 1024          # 2 MB
_PHOTO_EXTENSIONS = frozenset({"jpg", "jpeg", "png", "gif", "webp"})

# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

def _not_found() -> HTTPException:
    return HTTPException(
        status_code=404,
        detail={"code": "not_found", "message": "Listing not found."},
    )


def _listing_to_api(row: dict, *, include_contact: bool = False) -> dict:
    """Shape a listings row for public API output.

    contact_method and contact_value are excluded unless include_contact=True
    (§7.2: only reveal contact after the buyer clicks Contact Seller).
    """
    out = {
        "id":           row["id"],
        "doc_id":       f"M-{row['id']:03d}",
        "title":        row["title"],
        "description":  row.get("description"),
        "category":     row["category"],
        "condition":    row["condition"],
        "listing_type": row["listing_type"],
        "price_inr":    row["price_inr"],
        "college_id":   row.get("college_id"),
        "tags":         row.get("tags"),
        "status":       row["status"],
        "index_state":  row.get("index_state", "queued"),
        "has_photo":    row.get("photo_path") is not None,
        "created_at":   row.get("created_at"),
        "updated_at":   row.get("updated_at"),
    }
    if include_contact:
        out["contact_method"] = row.get("contact_method")
        out["contact_value"]  = row.get("contact_value")
    return out


def _colleges(conn) -> list[dict]:
    rows = conn.execute(
        "SELECT id, name, short_name FROM colleges ORDER BY name"
    ).fetchall()
    return [dict(r) for r in rows]


def _store_photo(file: UploadFile, raw: bytes) -> pathlib.Path:
    """Validate and store a listing photo. Returns path relative to ROOT."""
    ext = pathlib.Path(file.filename or "photo").suffix.lstrip(".").lower()
    if ext not in _PHOTO_EXTENSIONS:
        raise HTTPException(
            status_code=422,
            detail={"code": "invalid_photo",
                    "message": f"Photo must be one of: {', '.join(sorted(_PHOTO_EXTENSIONS))}."},
        )
    year = datetime.now(tz=timezone.utc).strftime("%Y")
    import uuid
    dest_dir = config.STORAGE_DIR / "listings" / year
    dest_dir.mkdir(parents=True, exist_ok=True)
    dest = dest_dir / f"{uuid.uuid4().hex}.{ext}"
    dest.write_bytes(raw)
    return dest.relative_to(config.ROOT)


# ---------------------------------------------------------------------------
# Page routes (HTML)
# ---------------------------------------------------------------------------

def _college_label(conn, college_id: int | None) -> str | None:
    if not college_id:
        return None
    c = conn.execute(
        "SELECT name, short_name FROM colleges WHERE id = ?", (college_id,)
    ).fetchone()
    if c is None:
        return str(college_id)
    return f"{c['name']} ({c['short_name']})" if c["name"] != c["short_name"] else c["short_name"]


@router.get("/listings/new", include_in_schema=False)
async def new_listing_page(request: Request):
    """Render the create-listing form."""
    with get_connection() as conn:
        colleges = _colleges(conn)
    return _TEMPLATES.TemplateResponse(
        request,
        "listing_new.html",
        {"colleges": colleges},
    )


@router.get("/listings/{listing_id}", include_in_schema=False)
async def listing_page(request: Request, listing_id: int):
    """Render the listing detail page."""
    current_user_id = request.session.get("user_id")
    prior_contact = None
    with get_connection() as conn:
        row = lst_repo.get(conn, listing_id)
        if row is None or row.get("status") == "removed":
            raise _not_found()
        contact_count = lst_repo.contact_count(conn, listing_id)
        college_label = _college_label(conn, row.get("college_id"))
        seller_row = conn.execute(
            "SELECT name FROM users WHERE id = ?", (row["seller_id"],)
        ).fetchone()
        seller_name = seller_row["name"] if seller_row else "Student Seller"
        similar_listings = [
            dict(r)
            for r in conn.execute(
                "SELECT l.id, l.title, l.category, l.listing_type, l.price_inr, l.condition, "
                "l.photo_path IS NOT NULL AS has_photo, c.short_name AS college "
                "FROM listings l LEFT JOIN colleges c ON c.id = l.college_id "
                "WHERE l.status = 'active' AND l.id != ? AND l.category = ? "
                "ORDER BY l.id DESC LIMIT 3",
                (listing_id, row["category"]),
            ).fetchall()
        ]
        if current_user_id and int(current_user_id) != row["seller_id"]:
            seen = conn.execute(
                "SELECT 1 FROM contact_events WHERE listing_id = ? AND buyer_id = ?",
                (listing_id, int(current_user_id)),
            ).fetchone()
            if seen:
                prior_contact = {
                    "contact_method":    row.get("contact_method"),
                    "contact_value":     row.get("contact_value"),
                    "suggested_message": f"Hi, is the {row['title']!r} still available?",
                }
    return _TEMPLATES.TemplateResponse(
        request,
        "listing.html",
        {
            "listing":          _listing_to_api(row),
            "contact_count":    contact_count,
            "seller_id":        row["seller_id"],
            "seller_name":      seller_name,
            "similar_listings": similar_listings,
            "current_user_id":  int(current_user_id) if current_user_id else None,
            "college_label":    college_label,
            "prior_contact":    prior_contact,
        },
    )


# ---------------------------------------------------------------------------
# API: create listing
# ---------------------------------------------------------------------------

@router.post("/api/listings", status_code=201)
async def create_listing(
    request: Request,
    title:          str        = Form(...),
    category:       str        = Form(...),
    condition:      str        = Form(...),
    college_id:     int        = Form(...),
    contact_method: str        = Form(...),
    contact_value:  str        = Form(...),
    listing_type:   str        = Form("sell"),
    price_inr:      int        = Form(0),
    description:    str        = Form(""),
    tags:           str        = Form(""),
    photo:          UploadFile = File(None),
    user_id:        int        = Depends(require_login),
):
    """
    Create a new marketplace listing (§7.1, §17.4a).

    Inserts listings row (status='active') + index_jobs 'add' row in one
    transaction. Returns 201 {"id", "doc_id", "index_state"}.
    """
    # Optional photo -----------------------------------------------------------
    photo_path: str | None = None
    if photo and photo.filename:
        raw_photo = await photo.read(_MAX_PHOTO_BYTES + 1)
        if len(raw_photo) > _MAX_PHOTO_BYTES:
            raise HTTPException(
                status_code=422,
                detail={"code": "photo_too_large",
                        "message": "Photo must be ≤ 2 MB."},
            )
        photo_path = str(_store_photo(photo, raw_photo))

    # DB transaction -----------------------------------------------------------
    with get_connection() as conn:
        row = lst_repo.create(
            conn,
            seller_id      = user_id,
            title          = title.strip()[:120],
            description    = description.strip()[:1000] or None,
            category       = category,
            condition      = condition,
            listing_type   = listing_type,
            price_inr      = max(0, price_inr),
            college_id     = college_id,
            tags           = tags.strip()[:500] or None,
            contact_method = contact_method,
            contact_value  = contact_value.strip()[:200],
            photo_path     = photo_path,
        )

    return JSONResponse(
        status_code=201,
        content={
            "id":          row["id"],
            "doc_id":      f"M-{row['id']:03d}",
            "index_state": row.get("index_state", "queued"),
        },
    )


# ---------------------------------------------------------------------------
# API: update / mark sold
# ---------------------------------------------------------------------------

@router.patch("/api/listings/{listing_id}")
async def update_listing(
    listing_id: int,
    request:    Request,
    user_id:    int = Depends(require_login),
):
    """
    Edit listing fields OR mark the listing sold.

    Accepts JSON body.

    Mark sold:
        {"status": "sold"}
        → listings.mark_sold() in one transaction:
          sets status='sold' AND enqueues a 'delete' index job (tombstone).

    Edit fields (any subset of updatable fields):
        {"price_inr": 400, "description": "Slight scratch."}
        → listings.update() re-enqueues an 'add' job so the new version
          shadows the old in the index.

    Only the listing's seller may call this endpoint.
    """
    body: dict = await request.json()

    with get_connection() as conn:
        row = lst_repo.get(conn, listing_id)
        if row is None or row.get("status") == "removed":
            raise _not_found()
        if row["seller_id"] != user_id:
            raise HTTPException(
                status_code=403,
                detail={"code": "forbidden",
                        "message": "Only the seller can edit this listing."},
            )

        # ── Mark sold ─────────────────────────────────────────────────────
        if body.get("status") == "sold":
            if row["status"] != "active":
                raise HTTPException(
                    status_code=409,
                    detail={"code": "not_active",
                            "message": "Only active listings can be marked sold."},
                )
            lst_repo.mark_sold(conn, listing_id)
            updated = lst_repo.get(conn, listing_id)
            return _listing_to_api(updated)

        # ── Edit fields ───────────────────────────────────────────────────
        # Strip any disallowed keys (status, seller_id, etc.) before passing
        # to the repo so we get a clean ValueError rather than a SQL error.
        allowed = {"title", "description", "category", "condition",
                   "listing_type", "price_inr", "tags"}
        fields = {k: v for k, v in body.items() if k in allowed}
        if not fields:
            raise HTTPException(
                status_code=422,
                detail={"code": "no_updatable_fields",
                        "message": "No updatable fields provided."},
            )
        if row["status"] != "active":
            raise HTTPException(
                status_code=409,
                detail={"code": "not_active",
                        "message": "Cannot edit a sold or removed listing."},
            )
        # Clamp string lengths
        if "title" in fields:
            fields["title"] = str(fields["title"])[:120]
        if "description" in fields:
            fields["description"] = str(fields["description"])[:1000] or None
        if "tags" in fields:
            fields["tags"] = str(fields["tags"])[:500] or None
        if "price_inr" in fields:
            fields["price_inr"] = max(0, int(fields["price_inr"]))

        updated = lst_repo.update(conn, listing_id, **fields)
        return _listing_to_api(updated)


# ---------------------------------------------------------------------------
# API: contact seller (§7.2 steps 2–4)
# ---------------------------------------------------------------------------

@router.post("/api/listings/{listing_id}/contact")
async def contact_seller(
    listing_id: int,
    user_id:    int = Depends(require_login),
):
    """
    Reveal the seller's contact details to a logged-in buyer (§7.2).

    §7.2 step 3 checks:
      - Listing must be 'active'.
      - Buyer must not be the seller.

    §7.2 step 4:
      - Logs a contact_events row (UNIQUE(listing_id, buyer_id) — idempotent).
      - Returns contact_method, contact_value, and a suggested message.

    A second call by the same buyer returns 409 (already revealed).
    """
    with get_connection() as conn:
        row = lst_repo.get(conn, listing_id)

        # Step 3a: listing must be active
        if row is None or row["status"] != "active":
            raise HTTPException(
                status_code=404,
                detail={"code": "not_found_or_inactive",
                        "message": "Listing not found or no longer active."},
            )

        # Step 3b: buyer must not be the seller
        if row["seller_id"] == user_id:
            raise HTTPException(
                status_code=403,
                detail={"code": "own_listing",
                        "message": "You cannot request your own contact details."},
            )

        # Step 4: log contact event and return details
        try:
            details = lst_repo.record_contact(conn, listing_id, buyer_id=user_id)
        except sqlite3.IntegrityError:
            # Already revealed — return the details again (buyer can re-read)
            raise HTTPException(
                status_code=409,
                detail={"code": "already_revealed",
                        "message": "You have already revealed this seller's contact."},
            )

    suggested = f"Hi, is the {row['title']!r} still available?"
    return {
        "contact_method":    details.get("contact_method"),
        "contact_value":     details.get("contact_value"),
        "suggested_message": suggested,
    }


# ---------------------------------------------------------------------------
# API: photo (public; listing id guards access)
# ---------------------------------------------------------------------------

@router.get("/api/listings/{listing_id}/photo", include_in_schema=False)
async def listing_photo(listing_id: int):
    """Serve the listing photo through an API endpoint (never a direct path)."""
    with get_connection() as conn:
        row = lst_repo.get(conn, listing_id)
    if row is None or not row.get("photo_path"):
        raise HTTPException(status_code=404,
                            detail={"code": "no_photo", "message": "No photo."})
    abs_path = (config.ROOT / row["photo_path"]).resolve()
    if not abs_path.exists():
        raise HTTPException(status_code=404,
                            detail={"code": "file_missing", "message": "Photo missing."})
    return FileResponse(str(abs_path))
