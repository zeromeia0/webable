"""Routes — Per-user wishlist and notes."""

from datetime import datetime

from fastapi import APIRouter, Depends, Form, Request
from fastapi.responses import HTMLResponse, JSONResponse, RedirectResponse
from sqlalchemy.orm import Session

from app.auth import current_user
from app.db import get_db
from app.services import dashboard_metrics, notes_service, numeric_input, wishlist_service, workspace_service
from app.web.common import (
    _user_month_totals,
    require_user,
    templates,
)

router = APIRouter()


@router.get("/wishlist", response_class=HTMLResponse)
def wishlist_page(request: Request, db: Session = Depends(get_db)):
    user = require_user(request, db)
    instances, primary = workspace_service.resolve_active_workspace(db, user, request)
    now_m = datetime.utcnow().strftime("%Y-%m")
    mt = _user_month_totals(user, [primary] if primary else [], now_m)
    safe_default = dashboard_metrics.safe_to_spend_amount(mt.get("current_month_savings", 0), dashboard_metrics.SAFE_TO_SPEND_DEFAULT_PCT)
    items = wishlist_service.list_items(db, user.id)
    items_view = []
    for it in items:
        aff = dashboard_metrics.wishlist_affordability(it.price_eur, safe_default)
        items_view.append({"item": it, "affordability": aff})
    return templates.TemplateResponse(
        request=request,
        name="wishlist.html",
        context={
            "request": request,
            "user": user,
            "workspace_for_nav": primary,
            "nav_active": "wishlist",
            "show_back_to_dashboard": True,
            "items_view": items_view,
            "safe_to_spend_default": safe_default,
            "month_totals": mt,
        },
    )


@router.post("/wishlist/add")
def wishlist_add(
    request: Request,
    name: str = Form(...),
    price_eur: str = Form(...),
    priority: str = Form("medium"),
    deadline: str = Form(""),
    db: Session = Depends(get_db),
):
    user = require_user(request, db)
    if not name.strip():
        return RedirectResponse("/wishlist?err=name", status_code=302)
    try:
        price = numeric_input.parse_positive_decimal(price_eur)
    except ValueError:
        return RedirectResponse("/wishlist?err=invalid_price", status_code=302)
    wishlist_service.add_item(db, user.id, name, price, priority=priority, deadline=deadline or None)
    return RedirectResponse("/wishlist", status_code=302)


@router.post("/wishlist/{item_id}/delete")
def wishlist_delete(item_id: int, request: Request, db: Session = Depends(get_db)):
    user = require_user(request, db)
    wishlist_service.delete_item(db, user.id, item_id)
    return RedirectResponse("/wishlist", status_code=302)


@router.get("/api/notes")
def api_notes_list(request: Request, db: Session = Depends(get_db)):
    user = current_user(request, db)
    if not user:
        return JSONResponse({"error": "auth_required"}, status_code=401)
    notes = notes_service.list_notes(db, user.id)
    return JSONResponse(
        {
            "notes": [
                {"id": n.id, "body": n.body, "created_at": n.created_at.isoformat() if n.created_at else ""}
                for n in notes
            ]
        }
    )


@router.post("/api/notes")
async def api_notes_create(request: Request, db: Session = Depends(get_db)):
    user = require_user(request, db)
    try:
        body = await request.json()
    except ValueError:  # missing or malformed JSON body
        body = {}
    text = (body.get("body") if isinstance(body, dict) else "") or ""
    if not str(text).strip():
        return JSONResponse({"success": False, "message": "Note text is required."}, status_code=400)
    note = notes_service.add_note(db, user.id, str(text))
    return JSONResponse(
        {
            "success": True,
            "note": {
                "id": note.id,
                "body": note.body,
                "created_at": note.created_at.isoformat() if note.created_at else "",
            },
        }
    )


@router.delete("/api/notes/{note_id}")
def api_notes_delete(note_id: int, request: Request, db: Session = Depends(get_db)):
    user = require_user(request, db)
    ok = notes_service.delete_note(db, user.id, note_id)
    if not ok:
        return JSONResponse({"success": False}, status_code=404)
    return JSONResponse({"success": True})


@router.get("/notes")
def notes_page_redirect():
    """Notes open from the floating N button; no separate page."""
    return RedirectResponse("/dashboard", status_code=302)


@router.post("/notes/add")
def notes_add(request: Request, body: str = Form(...), db: Session = Depends(get_db)):
    user = require_user(request, db)
    if not body.strip():
        return RedirectResponse("/notes?err=empty", status_code=302)
    notes_service.add_note(db, user.id, body)
    return RedirectResponse("/notes", status_code=302)


@router.post("/notes/{note_id}/delete")
def notes_delete(note_id: int, request: Request, db: Session = Depends(get_db)):
    user = require_user(request, db)
    notes_service.delete_note(db, user.id, note_id)
    return RedirectResponse("/notes", status_code=302)
