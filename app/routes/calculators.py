"""Routes — Investment and savings (emergency fund) calculators."""

from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi.responses import HTMLResponse, JSONResponse
from sqlalchemy.orm import Session

from app.db import get_db
from app.models import JobRun
from app.services import (
    emergency_fund_service,
    export_naming,
    investment_pdf,
    net_worth_service,
    projection_finance,
    savings_pdf,
    shared_workspace_service,
    tax_service,
    workspace_service,
)
from app.web.common import (
    _calculator_inputs,
    download_response,
    load_latest_completed_range_projection,
    log,
    pdf_currency_context,
    require_instance,
    require_user,
    templates,
    ws_currency,
)

router = APIRouter()


@router.get("/instances/{instance_id}/investment-calculator", response_class=HTMLResponse)
def investment_calculator_page(instance_id: int, request: Request, db: Session = Depends(get_db)):
    user = require_user(request, db)
    inst = require_instance(db, user, instance_id)
    instances = workspace_service.list_user_workspaces(db, user)
    latest_range = (
        db.query(JobRun)
        .filter(
            JobRun.instance_id == inst.id,
            JobRun.job_type == "calculate_range",
            JobRun.status == "done",
        )
        .order_by(JobRun.started_at.desc())
        .first()
    )
    return templates.TemplateResponse(
        request=request,
        name="investment_calculator.html",
        context={
            "request": request,
            "user": user,
            "instance": inst,
            "instances": instances,
            "workspace_for_nav": inst,
            "nav_active": "calculator",
            "latest_projection_job_id": latest_range.id if latest_range else None,
            "balances": net_worth_service.get_balances(inst.finance_db_path),
            "show_back_to_dashboard": True,
        },
    )


@router.post("/instances/{instance_id}/investment-calculator/simulate")
async def investment_calculator_simulate(instance_id: int, request: Request, db: Session = Depends(get_db)):
    user = require_user(request, db)
    inst = require_instance(db, user, instance_id)
    body = await request.json()
    result = projection_finance.run_investment_calculator(**_calculator_inputs(body or {}))
    s = result.get("summary") or {}
    tax = tax_service.apply_investment_tax(float(s.get("compound_growth", 0) or 0), tax_service.investment_tax_rate(inst.finance_db_path))
    tax["final_after_tax"] = round(float(s.get("final_balance", 0) or 0) - tax["tax"], 2)
    result["tax"] = tax
    return JSONResponse(result)


@router.post("/instances/{instance_id}/investment-calculator/pdf")
async def investment_calculator_pdf_export(instance_id: int, request: Request, db: Session = Depends(get_db)):
    user = require_user(request, db)
    inst = require_instance(db, user, instance_id)
    body = await request.json()
    calc_in = _calculator_inputs(body or {})
    annual = calc_in["annual_rate_pct"]
    calc_result = projection_finance.run_investment_calculator(**calc_in)
    pdf_inputs = dict(calc_in)
    if not pdf_inputs["compounding_per_year"]:
        pdf_inputs["compounding_per_year"] = "Effective annual rate"
    projection_result = None
    projection_label = None
    if bool(body.get("include_projection")):
        _inst2, _job2, rows = load_latest_completed_range_projection(db, user, instance_id)
        invest_pct = max(0.0, min(100.0, float(body.get("invest_pct", 15) or 15)))
        horizon_years = max(0.08, min(60.0, float(body.get("horizon_years", 5) or 5)))
        proj_rate = projection_finance.clamp_annual_rate(body.get("projection_annual_rate_pct", annual) or 0)
        projection_result = projection_finance.run_monthly_simulation(
            rows, invest_pct, proj_rate, horizon_years,
            initial_amount=max(0.0, float(body.get("projection_initial_amount") or 0)),
            contribution_timing=str(body.get("projection_contribution_timing") or "beginning"),
        )
        projection_label = (
            f"Latest long-range projection in this workspace · {invest_pct:g}% of monthly savings · "
            f"{horizon_years:g} yr horizon @ {proj_rate:g}% APR"
        )
    cur, rates, fx_at = pdf_currency_context(body.get("display_currency"), ws_currency(inst))
    try:
        pdf_bytes = investment_pdf.build_investment_calculator_pdf(
            workspace_name=inst.name,
            calculator_inputs=pdf_inputs,
            calculator_result=calc_result,
            projection_result=projection_result,
            projection_label=projection_label,
            display_currency=cur,
            fx_rates=rates,
            fx_updated_at=fx_at,
        )
    except ImportError as exc:
        raise HTTPException(
            status_code=503,
            detail="PDF export needs optional packages: pip install reportlab matplotlib pypdf",
        ) from exc
    fname = export_naming.workspace_filename(inst, "Investment-Projection", "pdf")
    return download_response(pdf_bytes, "application/pdf", fname)


@router.get("/instances/{instance_id}/savings-calculator", response_class=HTMLResponse)
def savings_calculator_page(instance_id: int, request: Request, db: Session = Depends(get_db)):
    user = require_user(request, db)
    inst = require_instance(db, user, instance_id)
    instances = workspace_service.list_user_workspaces(db, user)
    return templates.TemplateResponse(
        request=request,
        name="savings_calculator.html",
        context={
            "request": request,
            "user": user,
            "instance": inst,
            "instances": instances,
            "workspace_for_nav": inst,
            "nav_active": "savings",
            "show_back_to_dashboard": True,
            "balances": net_worth_service.get_balances(inst.finance_db_path),
        },
    )


@router.get("/instances/{instance_id}/api/savings/saved-expenses-summary")
def api_savings_saved_expenses_summary(
    instance_id: int,
    request: Request,
    month: str | None = None,
    db: Session = Depends(get_db),
):
    from app.services import savings_expenses_service

    user = require_user(request, db)
    inst = require_instance(db, user, instance_id)
    try:
        if shared_workspace_service.is_shared(inst):
            summary = shared_workspace_service.combined_saved_expenses(db, inst, month)
        else:
            summary = savings_expenses_service.summarize_saved_expenses(inst.finance_db_path, month)
        return JSONResponse(summary)
    except Exception as exc:
        log.warning("saved expenses summary failed: %s", exc)
        return JSONResponse(
            {"error": "Could not load saved expenses.", "has_data": False, "categories": {}, "monthly_total": 0},
            status_code=500,
        )


@router.post("/instances/{instance_id}/savings-calculator/calculate")
async def savings_calculator_calculate(instance_id: int, request: Request, db: Session = Depends(get_db)):
    user = require_user(request, db)
    require_instance(db, user, instance_id)
    body = await request.json()
    result = emergency_fund_service.compute(body or {})
    return JSONResponse(result)


@router.post("/instances/{instance_id}/savings-calculator/pdf")
async def savings_calculator_pdf(instance_id: int, request: Request, db: Session = Depends(get_db)):
    user = require_user(request, db)
    inst = require_instance(db, user, instance_id)
    body = await request.json()
    result = emergency_fund_service.compute(body or {})
    cur, rates, fx_at = pdf_currency_context(body.get("display_currency"), ws_currency(inst))
    try:
        pdf_bytes = savings_pdf.build_savings_calculator_pdf(
            workspace_name=inst.name,
            inputs=body or {},
            result=result,
            display_currency=cur,
            fx_rates=rates,
            fx_updated_at=fx_at,
        )
    except ImportError as exc:
        log.exception("savings pdf import error")
        raise HTTPException(status_code=503, detail="PDF export unavailable") from exc
    except Exception as exc:
        log.exception("savings pdf failed")
        raise HTTPException(status_code=500, detail="PDF generation failed") from exc
    fname = export_naming.workspace_filename(inst, "Emergency-Fund", "pdf")
    return download_response(pdf_bytes, "application/pdf", fname)
