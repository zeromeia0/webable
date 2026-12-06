"""Routes — Dashboard, timeline, end-of-month summary, learning page and the expenses panel."""

from datetime import date, datetime

from fastapi import APIRouter, Depends, Form, HTTPException, Request
from fastapi.responses import HTMLResponse, JSONResponse, RedirectResponse
from sqlalchemy.orm import Session

from app.auth import current_user
from app.db import get_db
from app.models import BankStatement, JobRun, MotherInsightEvent
from app.services import (
    bank_balance_link,
    category_breakdown_service,
    currency_service,
    dashboard_metrics,
    eom_summary_pdf,
    eom_summary_service,
    expense_panel,
    export_naming,
    financial_timeline_service,
    instance_service,
    monthly_snapshot_service,
    net_worth_service,
    workspace_service,
)
from app.web.common import (
    ROOT,
    _resolve_workspace,
    build_dashboard_chart_data,
    build_mother_output,
    dashboard_intelligence,
    download_response,
    human_job_view,
    humanize_delta,
    pdf_currency_context,
    require_instance,
    require_user,
    templates,
    ws_currency,
)

router = APIRouter()


@router.get("/dashboard", response_class=HTMLResponse)
def dashboard(request: Request, db: Session = Depends(get_db)):
    user = require_user(request, db)
    instances, active = workspace_service.resolve_active_workspace(db, user, request)
    metadata = {ins.id: instance_service.list_metadata(ins.finance_db_path, ins.logic_db_path) for ins in instances}
    member_ids = [ins.id for ins in instances]  # shared workspaces stay off the dashboard
    jobs = (
        db.query(JobRun)
        .filter(JobRun.instance_id.in_(member_ids) if member_ids else JobRun.instance_id == -1)
        .order_by(JobRun.started_at.desc())
        .limit(20)
        .all()
    )
    intelligence = dashboard_intelligence(instances, jobs, metadata)
    jobs_view = [human_job_view(job, user.enable_iefp_mode) for job in jobs]
    now_m = datetime.utcnow().strftime("%Y-%m")
    month_rows = []
    chart_scope = [active] if active else instances
    for ins in chart_scope:
        if ins:
            month_rows.append(
                instance_service.month_summary(
                    ins.finance_db_path,
                    ins.logic_db_path,
                    now_m,
                    include_iefp=bool(user.enable_iefp_mode),
                )
            )
    month_totals = dashboard_metrics.aggregate_current_month_totals(month_rows) if month_rows else {}
    primary = active or (instances[0] if instances else None)
    # Workspaces can use different currencies, so insights never aggregate across them.
    mother_output = build_mother_output(intelligence, jobs, metadata, [primary] if primary else [], month_totals=month_totals)
    breakdown_range = request.query_params.get("breakdown_range") or category_breakdown_service.DEFAULT_RANGE
    category_breakdown = (
        category_breakdown_service.build_category_breakdown(primary.finance_db_path, breakdown_range) if primary else None
    )
    if primary:
        eom_summary_service.ensure_eom_snapshots(db, primary, user, max_months=6)
    chart_data = build_dashboard_chart_data(db, user, instances, active=active)
    insights = db.query(MotherInsightEvent).filter(MotherInsightEvent.owner_id == user.id).order_by(MotherInsightEvent.created_at.desc()).limit(10).all()
    latest_statement = None
    if primary:
        latest_statement = (
            db.query(BankStatement)
            .filter(BankStatement.instance_id == primary.id)
            .order_by(BankStatement.created_at.desc())
            .first()
        )
    roles = workspace_service.membership_map(db, user)
    if primary:
        bank_balance_link.safe_sync(db, ROOT, primary)
    nw = net_worth_service.summary(primary.finance_db_path) if primary else None
    return templates.TemplateResponse(
        request=request,
        name="dashboard.html",
        context={
            "request": request,
            "user": user,
            "instances": instances,
            "active_workspace": active,
            "workspace_roles": roles,
            "primary_instance": primary,
            "workspace_for_nav": primary,
            "nav_active": "overview",
            "jobs_view": jobs_view,
            "intelligence": intelligence,
            "chart_data": chart_data,
            "mother_output": mother_output,
            "insights": insights,
            "humanize_delta": humanize_delta,
            "show_back_to_dashboard": False,
            "current_month": now_m,
            "latest_bank_statement": latest_statement,
            "oneoff_categories": list(instance_service.ONEOFF_CATEGORIES),
            "category_breakdown": category_breakdown,
            "currency_options": currency_service.currency_options(),
            "workspace_currency": ws_currency(primary),
            "savings_reserved": nw["totals"]["emergency_fund"] if nw else 0.0,
            "savings_reserved_months": nw["emergency"]["months_covered"] if nw else None,
            "savings_reserved_can_edit": bool(primary) and workspace_service.role_allows(roles.get(primary.id), "edit"),
        },
    )


@router.get("/instances/{instance_id}/category-breakdown")
def category_breakdown_data(instance_id: int, request: Request, range: str | None = None, db: Session = Depends(get_db)):
    user = require_user(request, db)
    inst = require_instance(db, user, instance_id)
    data = category_breakdown_service.build_category_breakdown(inst.finance_db_path, range)
    data["currency"] = ws_currency(inst)
    data["workspace"] = inst.name
    return JSONResponse(data)


@router.get("/timeline", response_class=HTMLResponse)
def timeline_page(
    request: Request,
    db: Session = Depends(get_db),
    instance_id: int | None = None,
    month: str | None = None,
    event_type: str | None = None,
):
    user = require_user(request, db)
    instances, inst = _resolve_workspace(db, user, instance_id)
    events: list = []
    grouped: list = []
    if inst:
        eom_summary_service.ensure_eom_snapshots(db, inst, user, max_months=12)
        events = financial_timeline_service.build_timeline_events(
            db,
            user,
            inst,
            month_filter=month or None,
            type_filter=event_type or None,
            include_iefp=bool(user.enable_iefp_mode),
        )
        grouped = financial_timeline_service.group_events_by_date(events)
    snapshots = monthly_snapshot_service.list_monthly_snapshots(db, inst.id) if inst else []
    return templates.TemplateResponse(
        request=request,
        name="timeline.html",
        context={
            "request": request,
            "user": user,
            "instances": instances,
            "instance": inst,
            "workspace_for_nav": inst or (instances[0] if instances else None),
            "nav_active": "timeline",
            "show_back_to_dashboard": True,
            "events": events,
            "grouped_events": grouped,
            "month_filter": month or "",
            "event_type_filter": event_type or "",
            "snapshots": snapshots,
        },
    )


@router.get("/eom-summary", response_class=HTMLResponse)
def eom_summary_page(
    request: Request,
    db: Session = Depends(get_db),
    instance_id: int | None = None,
    year: int | None = None,
    month: int | None = None,
    month_q: str | None = None,
):
    user = require_user(request, db)
    instances, inst = _resolve_workspace(db, user, instance_id)
    summary = None
    snapshots: list = []
    if inst:
        sync = eom_summary_service.ensure_eom_snapshots(db, inst, user, max_months=24)
        snapshots = monthly_snapshot_service.list_monthly_snapshots(db, inst.id)
        today = date.today()
        if month_q and len(month_q) >= 7:
            sel_y, sel_m = monthly_snapshot_service.month_str_to_parts(month_q[:7])
        else:
            sel_y = year or today.year
            sel_m = month or today.month
        summary = eom_summary_service.resolve_summary_for_display(db, inst, user, sel_y, sel_m)
        summary["_sync"] = sync
    return templates.TemplateResponse(
        request=request,
        name="eom_summary.html",
        context={
            "request": request,
            "user": user,
            "instances": instances,
            "instance": inst,
            "workspace_for_nav": inst or (instances[0] if instances else None),
            "nav_active": "eom",
            "show_back_to_dashboard": True,
            "snapshots": snapshots,
            "summary": summary,
            "selected_year": year,
            "selected_month": month,
        },
    )


@router.post("/eom-summary/generate")
def eom_summary_generate(
    request: Request,
    db: Session = Depends(get_db),
    instance_id: int = Form(...),
    year: int = Form(...),
    month: int = Form(...),
):
    user = require_user(request, db)
    inst = require_instance(db, user, instance_id)
    monthly_snapshot_service.generate_monthly_snapshot(db, inst, year, month, user)
    return RedirectResponse(f"/eom-summary?instance_id={instance_id}&year={year}&month={month}", status_code=302)


@router.get("/eom-summary/current/pdf")
def eom_summary_current_pdf(
    request: Request,
    db: Session = Depends(get_db),
    instance_id: int | None = None,
    display_currency: str | None = None,
):
    user = require_user(request, db)
    _, inst = _resolve_workspace(db, user, instance_id)
    if not inst:
        raise HTTPException(status_code=404, detail="No workspace")
    now = datetime.utcnow()
    summary = eom_summary_service.build_live_preview(db, inst, user)
    is_preview = bool(summary.get("is_preview"))
    cur, rates, fx_at = pdf_currency_context(display_currency, ws_currency(inst))
    try:
        pdf_bytes = eom_summary_pdf.build_eom_summary_pdf(
            workspace_name=inst.name,
            summary=summary,
            is_preview=is_preview,
            display_currency=cur,
            fx_rates=rates,
            fx_updated_at=fx_at,
        )
    except ImportError as exc:
        raise HTTPException(
            status_code=503,
            detail="PDF export needs optional packages: pip install reportlab",
        ) from exc
    fname = export_naming.workspace_filename(inst, "EOM-Preview", "pdf", month=now.strftime("%Y-%m"))
    return download_response(pdf_bytes, "application/pdf", fname)


@router.get("/eom-summary/{year}/{month}/pdf")
def eom_summary_month_pdf(
    year: int,
    month: int,
    request: Request,
    db: Session = Depends(get_db),
    instance_id: int | None = None,
    display_currency: str | None = None,
    preview: int = 0,
):
    user = require_user(request, db)
    _, inst = _resolve_workspace(db, user, instance_id)
    if not inst:
        raise HTTPException(status_code=404, detail="No workspace")
    today = date.today()
    is_current = year == today.year and month == today.month
    row = monthly_snapshot_service.get_monthly_snapshot(db, inst.id, year, month)
    if row and not preview:
        summary = monthly_snapshot_service.snapshot_row_to_payload(row)
        is_preview = False
    else:
        summary = eom_summary_service.build_live_preview(
            db, inst, user, month_str=monthly_snapshot_service.parts_to_month_str(year, month)
        )
        is_preview = is_current or bool(preview)
    cur, rates, fx_at = pdf_currency_context(display_currency, ws_currency(inst))
    try:
        pdf_bytes = eom_summary_pdf.build_eom_summary_pdf(
            workspace_name=inst.name,
            summary=summary,
            is_preview=is_preview,
            display_currency=cur,
            fx_rates=rates,
            fx_updated_at=fx_at,
        )
    except ImportError as exc:
        raise HTTPException(status_code=503, detail="PDF export needs optional packages: pip install reportlab") from exc
    tag = "EOM-Preview" if is_preview else "EOM-Summary"
    fname = export_naming.workspace_filename(inst, tag, "pdf", month=f"{year:04d}-{month:02d}")
    return download_response(pdf_bytes, "application/pdf", fname)


@router.get("/api/expenses/panel")
def api_expenses_panel(request: Request, db: Session = Depends(get_db)):
    user = current_user(request, db)
    if not user:
        return JSONResponse({"error": "auth_required"}, status_code=401)
    _all, active = workspace_service.resolve_active_workspace(db, user, request)
    instances = [active] if active else []
    now_m = datetime.utcnow().strftime("%Y-%m")
    month_rows = [
        instance_service.month_summary(
            ins.finance_db_path,
            ins.logic_db_path,
            now_m,
            include_iefp=bool(user.enable_iefp_mode),
        )
        for ins in instances
    ]
    month_totals = dashboard_metrics.aggregate_current_month_totals(month_rows) if month_rows else {}
    payload = expense_panel.build_expense_panel_payload(instances, month_totals=month_totals)
    return JSONResponse(payload)


@router.get("/learn", response_class=HTMLResponse)
def learn_finance(request: Request, db: Session = Depends(get_db)):
    user = require_user(request, db)
    _instances, primary = workspace_service.resolve_active_workspace(db, user, request)
    return templates.TemplateResponse(
        request=request,
        name="learn_finance.html",
        context={
            "request": request,
            "user": user,
            "workspace_for_nav": primary,
            "nav_active": "learn",
            "show_back_to_dashboard": True,
        },
    )
