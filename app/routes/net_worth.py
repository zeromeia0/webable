"""Routes — Net worth: assets, debts and linked balances."""

from datetime import datetime

from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi.responses import HTMLResponse, JSONResponse
from sqlalchemy.orm import Session
from starlette.concurrency import run_in_threadpool

from app.db import get_db
from app.services import bank_balance_link, banks, net_worth_service, workspace_service
from app.web.common import (
    ROOT,
    _json_body,
    _synced_net_worth,
    require_instance,
    require_user,
    templates,
)

router = APIRouter()


# ---------------------------------------------------------------------------
# Net worth, emergency fund and invested balances
# ---------------------------------------------------------------------------


@router.get("/instances/{instance_id}/net-worth", response_class=HTMLResponse)
def net_worth_page(instance_id: int, request: Request, db: Session = Depends(get_db)):
    user = require_user(request, db)
    inst, member = workspace_service.require_workspace(db, user, instance_id, "read")
    instances = workspace_service.list_user_workspaces(db, user)
    return templates.TemplateResponse(
        request=request,
        name="net_worth.html",
        context={
            "request": request,
            "user": user,
            "instance": inst,
            "instances": instances,
            "workspace_for_nav": inst,
            "nav_active": "net_worth",
            "show_back_to_dashboard": True,
            "net_worth": _synced_net_worth(db, inst),
            "can_edit": workspace_service.role_allows(member.role, "edit"),
        },
    )


@router.get("/instances/{instance_id}/api/net-worth")
def api_net_worth(instance_id: int, request: Request, db: Session = Depends(get_db)):
    user = require_user(request, db)
    inst = require_instance(db, user, instance_id)
    return JSONResponse(_synced_net_worth(db, inst))


@router.post("/instances/{instance_id}/api/net-worth/link")
async def api_net_worth_link(instance_id: int, request: Request, db: Session = Depends(get_db)):
    """Link the emergency fund to a bank's statements ({"bank": "REV"}) or unlink it ({"bank": null})."""
    user = require_user(request, db)
    inst = require_instance(db, user, instance_id, action="edit")
    body = await _json_body(request)
    kb = banks.resolve(str(body.get("bank") or "")) if body.get("bank") else None
    if body.get("bank") and not kb:
        raise HTTPException(status_code=400, detail="Unknown bank.")
    try:
        await run_in_threadpool(bank_balance_link.link, db, ROOT, inst, kb.code if kb else None)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    return JSONResponse(net_worth_service.summary(inst.finance_db_path, with_history=True))


@router.post("/instances/{instance_id}/api/balances")
async def api_set_balances(instance_id: int, request: Request, db: Session = Depends(get_db)):
    """Set the emergency fund and/or invested amount. Missing or empty fields stay unchanged."""
    user = require_user(request, db)
    inst = require_instance(db, user, instance_id, action="edit")
    body = await _json_body(request)
    try:
        values = {k: net_worth_service.parse_amount(body.get(k), allow_empty=True) for k in net_worth_service.BALANCE_KEYS}
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    for key in net_worth_service.get_links(inst.finance_db_path):
        values[key] = None  # linked to a bank: it follows the statements, not the form
    net_worth_service.set_balances(inst.finance_db_path, **values)
    inst.last_activity_at = datetime.utcnow()
    db.add(inst)
    db.commit()
    return JSONResponse(net_worth_service.summary(inst.finance_db_path, with_history=True))


@router.post("/instances/{instance_id}/api/net-worth/items")
async def api_net_worth_add(instance_id: int, request: Request, db: Session = Depends(get_db)):
    user = require_user(request, db)
    inst = require_instance(db, user, instance_id, action="create")
    body = await _json_body(request)
    try:
        net_worth_service.add_item(
            inst.finance_db_path, body.get("kind", ""), body.get("name", ""), body.get("amount"),
            category=body.get("category"), note=body.get("note"),
        )
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    return JSONResponse(net_worth_service.summary(inst.finance_db_path, with_history=True))


@router.post("/instances/{instance_id}/api/net-worth/items/{item_id}")
async def api_net_worth_update(instance_id: int, item_id: int, request: Request, db: Session = Depends(get_db)):
    user = require_user(request, db)
    inst = require_instance(db, user, instance_id, action="edit")
    body = await _json_body(request)
    try:
        net_worth_service.update_item(
            inst.finance_db_path, item_id, body.get("kind", ""), body.get("name", ""), body.get("amount"),
            category=body.get("category"), note=body.get("note"),
        )
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    except LookupError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    return JSONResponse(net_worth_service.summary(inst.finance_db_path, with_history=True))


@router.delete("/instances/{instance_id}/api/net-worth/items/{item_id}")
def api_net_worth_delete(instance_id: int, item_id: int, request: Request, db: Session = Depends(get_db)):
    user = require_user(request, db)
    inst = require_instance(db, user, instance_id, action="delete")
    try:
        net_worth_service.delete_item(inst.finance_db_path, item_id)
    except LookupError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    return JSONResponse(net_worth_service.summary(inst.finance_db_path, with_history=True))
