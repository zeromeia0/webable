"""Routes — Tax rules and the Portuguese IRS calculator."""

from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi.responses import HTMLResponse, JSONResponse
from sqlalchemy.orm import Session

from app.db import get_db
from app.services import pt_tax, tax_service, workspace_service
from app.web.common import (
    _json_body,
    _taxes_payload,
    require_instance,
    require_user,
    templates,
)

router = APIRouter()


@router.get("/instances/{instance_id}/taxes", response_class=HTMLResponse)
def taxes_page(instance_id: int, request: Request, db: Session = Depends(get_db)):
    user = require_user(request, db)
    inst, member = workspace_service.require_workspace(db, user, instance_id, "read")
    instances = workspace_service.list_user_workspaces(db, user)
    return templates.TemplateResponse(
        request=request,
        name="taxes.html",
        context={
            "request": request,
            "user": user,
            "instance": inst,
            "instances": instances,
            "workspace_for_nav": inst,
            "nav_active": "taxes",
            "show_back_to_dashboard": True,
            "taxes": _taxes_payload(user, inst),
            "pt_tax_options": pt_tax.options(),
            "can_edit": workspace_service.role_allows(member.role, "edit"),
        },
    )


@router.get("/instances/{instance_id}/api/taxes")
def api_taxes(instance_id: int, request: Request, db: Session = Depends(get_db)):
    user = require_user(request, db)
    inst = require_instance(db, user, instance_id)
    return JSONResponse(_taxes_payload(user, inst))


@router.post("/instances/{instance_id}/api/taxes")
async def api_taxes_add(instance_id: int, request: Request, db: Session = Depends(get_db)):
    user = require_user(request, db)
    inst = require_instance(db, user, instance_id, action="create")
    body = await _json_body(request)
    try:
        rule_id = tax_service.add_rule(
            inst.finance_db_path, body.get("name", ""), body.get("rate_pct"), body.get("fixed_monthly"),
            body.get("on_investments"), body.get("note"),
        )
        # Optional: assign the new tax to incomes straight away.
        assignments = tax_service.assignments(inst.finance_db_path)
        for iid in tax_service.parse_tax_ids(body.get("income_ids") or []):
            current = assignments.get(f"recurring:{iid}", [])
            tax_service.set_income_taxes(inst.finance_db_path, "recurring", iid, current + [rule_id])
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    return JSONResponse(_taxes_payload(user, inst))


@router.post("/instances/{instance_id}/api/taxes/pt-calculator")
async def api_taxes_pt_calculator(instance_id: int, request: Request, db: Session = Depends(get_db)):
    """Portuguese salary calculator: gross annual → net after IRS / Social Security. Stores nothing."""
    user = require_user(request, db)
    require_instance(db, user, instance_id)
    body = await _json_body(request)
    try:
        return JSONResponse(pt_tax.calculate(pt_tax.profile_from_dict(body)))
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@router.post("/instances/{instance_id}/api/taxes/{rule_id}")
async def api_taxes_update(instance_id: int, rule_id: int, request: Request, db: Session = Depends(get_db)):
    user = require_user(request, db)
    inst = require_instance(db, user, instance_id, action="edit")
    body = await _json_body(request)
    try:
        if set(body) == {"active"}:
            tax_service.set_active(inst.finance_db_path, rule_id, bool(body["active"]))
        else:
            tax_service.update_rule(
                inst.finance_db_path, rule_id, body.get("name", ""), body.get("rate_pct"), body.get("fixed_monthly"),
                body.get("on_investments"), body.get("note"), active=bool(body.get("active", True)),
            )
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    except LookupError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    return JSONResponse(_taxes_payload(user, inst))


@router.delete("/instances/{instance_id}/api/taxes/{rule_id}")
def api_taxes_delete(instance_id: int, rule_id: int, request: Request, db: Session = Depends(get_db)):
    user = require_user(request, db)
    inst = require_instance(db, user, instance_id, action="delete")
    try:
        tax_service.delete_rule(inst.finance_db_path, rule_id)
    except LookupError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    return JSONResponse(_taxes_payload(user, inst))
