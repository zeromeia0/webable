"""Routes — Spending reports, projection and results PDFs, investment simulation data."""

from datetime import date, datetime

from fastapi import APIRouter, Depends, Form, HTTPException, Request
from fastapi.responses import HTMLResponse, JSONResponse
from sqlalchemy.orm import Session

from app.db import get_db
from app.models import JobRun
from app.services import (
    bank_balance_link,
    bank_statement_service,
    banks,
    document_service,
    export_naming,
    net_worth_service,
    projection_finance,
    projection_pdf,
    reports_pdf,
    statement_reports,
    tax_service,
    workspace_service,
)
from app.web.common import (
    ROOT,
    build_projection_output,
    build_reports_payload,
    build_workspace_spending_report,
    download_response,
    human_job_view,
    load_completed_range_projection,
    load_latest_completed_range_projection,
    log,
    parse_metrics,
    pdf_currency_context,
    reports_range_label,
    require_instance,
    require_user,
    resolve_report_date_range,
    templates,
    ws_currency,
)

router = APIRouter()


@router.get("/instances/{instance_id}/reports", response_class=HTMLResponse)
def reports_page(instance_id: int, request: Request, db: Session = Depends(get_db)):
    user = require_user(request, db)
    inst = require_instance(db, user, instance_id)
    instances = workspace_service.list_user_workspaces(db, user)
    base = build_reports_payload(inst)
    statements = bank_statement_service.list_for_instance(db, inst.id)
    doc_categories = [
        {"category": c, "documents": document_service.list_documents(db, c.id)}
        for c in document_service.list_categories(db, inst.id)
    ]
    doc_banks: dict[int, str] = {}
    for entry in doc_categories:
        for d in entry["documents"]:
            src = (d.source or "").split("·")[-1].strip()
            kb = banks.resolve(src) if src else None
            if kb:
                doc_banks[d.id] = kb.label
    report_defaults: dict[int, int | None] = {}
    for s_ in statements:
        rb = statement_reports.get_bank(s_.bank_name) or (
            None if s_.bank_name else statement_reports.detect_bank(s_.text_excerpt)
        )
        if rb:
            cat = document_service.suggested_report_category(db, inst.id, rb.report_prefix, rb.name)
            report_defaults[s_.id] = cat.id if cat else None
    try:
        revolut_overview = bank_balance_link.overview(db, ROOT, inst.id)
    except Exception:  # noqa: BLE001 — never break the page over the overview
        log.exception("revolut overview failed")
        revolut_overview = None
    return templates.TemplateResponse(
        request=request,
        name="reports.html",
        context={
            "request": request,
            "user": user,
            "instance": inst,
            "instances": instances,
            "workspace_for_nav": inst,
            "nav_active": "reports",
            "report_bootstrap": base,
            "bank_statements": statements,
            "bank_options": banks.picker_options(),
            "bank_labels": {s.id: (kb.label if (kb := banks.resolve(s.bank_name)) else None) for s in statements},
            "report_bank_names": [b.name for b in statement_reports.BANKS],
            "doc_categories": doc_categories,
            "report_defaults": report_defaults,
            "doc_banks": doc_banks,
            "revolut_overview": revolut_overview,
            "nw_links": net_worth_service.get_links(inst.finance_db_path),
            "show_back_to_dashboard": True,
        },
    )


@router.get("/instances/{instance_id}/reports/data")
def reports_data(
    instance_id: int,
    request: Request,
    preset: str | None = None,
    start_date: str | None = None,
    end_date: str | None = None,
    db: Session = Depends(get_db),
):
    user = require_user(request, db)
    inst = require_instance(db, user, instance_id)
    start_d, end_d = resolve_report_date_range(preset, start_date, end_date)
    return JSONResponse(build_workspace_spending_report(inst, start_d, end_d))


@router.post("/instances/{instance_id}/reports/pdf")
def reports_pdf_export(
    instance_id: int,
    request: Request,
    preset: str | None = Form(None),
    start_date: str | None = Form(None),
    end_date: str | None = Form(None),
    display_currency: str | None = Form(None),
    db: Session = Depends(get_db),
):
    user = require_user(request, db)
    inst = require_instance(db, user, instance_id)
    start_d, end_d = resolve_report_date_range(preset, start_date, end_date)
    report = build_workspace_spending_report(inst, start_d, end_d)
    if report.get("range") and report["range"].get("start") and report["range"].get("end"):
        label = reports_range_label(None, date.fromisoformat(report["range"]["start"]), date.fromisoformat(report["range"]["end"]))
    else:
        label = reports_range_label(preset, start_d, end_d)
    cur, rates, fx_at = pdf_currency_context(display_currency, ws_currency(inst))
    try:
        pdf_bytes = reports_pdf.build_reports_pdf(
            workspace_name=inst.name,
            range_label=label,
            report=report,
            display_currency=cur,
            fx_rates=rates,
            fx_updated_at=fx_at,
        )
    except ImportError as exc:
        raise HTTPException(
            status_code=503,
            detail="PDF export needs optional packages: pip install reportlab matplotlib pypdf",
        ) from exc
    rng = report.get("range") or {}
    fname = export_naming.workspace_filename(
        inst, "Spending-Report", "pdf", start=rng.get("start") or start_d, end=rng.get("end") or end_d
    )
    return download_response(pdf_bytes, "application/pdf", fname)


@router.get("/instances/{instance_id}/investment-simulation")
def investment_simulation(
    instance_id: int,
    request: Request,
    job_id: int | None = None,
    invest_pct: float = 15.0,
    annual_rate: float = 5.0,
    horizon_years: float = 5.0,
    initial_amount: float = 0.0,
    contribution_timing: str = "beginning",
    db: Session = Depends(get_db),
):
    user = require_user(request, db)
    if job_id is not None:
        _inst, _job, rows = load_completed_range_projection(db, user, instance_id, int(job_id))
    else:
        _inst, _job, rows = load_latest_completed_range_projection(db, user, instance_id)
    invest_pct = max(0.0, min(100.0, float(invest_pct)))
    annual_rate = projection_finance.clamp_annual_rate(annual_rate)
    horizon_years = max(0.08, min(60.0, float(horizon_years)))
    sim = projection_finance.run_monthly_simulation(
        rows, invest_pct, annual_rate, horizon_years,
        initial_amount=max(0.0, float(initial_amount)), contribution_timing=contribution_timing,
    )
    chart = {
        "months": [r["month"] for r in sim["rows"]],
        "month_index": [r["month_index"] for r in sim["rows"]],
        "accumulated_wealth": [r["accumulated_wealth"] for r in sim["rows"]],
        "investment_balance": [r["investment_balance"] for r in sim["rows"]],
        "cumulative_contributed": [r["cumulative_contributed"] for r in sim["rows"]],
        "compounded_profit": [r["compounded_profit"] for r in sim["rows"]],
    }
    n_proj = len(rows)
    projection_tooltip: list[dict] = []
    for k in range(len(sim["rows"])):
        if k < n_proj:
            pr = rows[k]
            income = float(pr.get("total_before_expenses", 0) or 0)
            exp = float(pr.get("expenses", 0) or 0)
            sav = float(pr.get("estimated_savings", 0) or 0)
            projection_tooltip.append(
                {
                    "month": pr.get("month"),
                    "projected_income": income,
                    "projected_expenses": exp,
                    "projected_savings": sav,
                    "net_result": sav,
                }
            )
        else:
            projection_tooltip.append(
                {
                    "month": sim["rows"][k]["month"],
                    "projected_income": None,
                    "projected_expenses": None,
                    "projected_savings": float(sim["meta"].get("extended_monthly_savings_base", 0) or 0),
                    "net_result": None,
                    "note": "Beyond stored projection window; contribution uses extended savings base.",
                }
            )
    inv_tax = None
    if sim["summary"]:
        inv_tax = tax_service.apply_investment_tax(
            float(sim["summary"].get("final_compounded_profit", 0) or 0), tax_service.investment_tax_rate(_inst.finance_db_path)
        )
        inv_tax["final_after_tax"] = round(float(sim["summary"].get("final_investment_balance", 0) or 0) - inv_tax["tax"], 2)
    return JSONResponse(
        {"summary": sim["summary"], "meta": sim["meta"], "chart": chart, "projection_tooltip": projection_tooltip, "tax": inv_tax}
    )


@router.post("/instances/{instance_id}/projection-report")
def projection_report_pdf(
    instance_id: int,
    request: Request,
    job_id: int | None = Form(None),
    invest_pct: float = Form(15.0),
    annual_rate: float = Form(5.0),
    horizon_years: float = Form(5.0),
    initial_amount: float = Form(0.0),
    contribution_timing: str = Form("beginning"),
    display_currency: str | None = Form(None),
    db: Session = Depends(get_db),
):
    user = require_user(request, db)
    if job_id is not None:
        inst, job, rows = load_completed_range_projection(db, user, instance_id, int(job_id))
    else:
        inst, job, rows = load_latest_completed_range_projection(db, user, instance_id)
    invest_pct = max(0.0, min(100.0, float(invest_pct)))
    annual_rate = projection_finance.clamp_annual_rate(annual_rate)
    horizon_years = max(0.08, min(60.0, float(horizon_years)))
    sim = projection_finance.run_monthly_simulation(
        rows, invest_pct, annual_rate, horizon_years,
        initial_amount=max(0.0, float(initial_amount)), contribution_timing=contribution_timing,
    )
    details = build_projection_output(rows, ws_currency(inst))
    cur, rates, fx_at = pdf_currency_context(display_currency, ws_currency(inst))
    try:
        pdf_bytes = projection_pdf.build_projection_report_pdf(
            workspace_name=inst.name,
            job_id=job.id,
            job_started=job.started_at,
            projection_rows=rows,
            output_details=details,
            sim=sim,
            display_currency=cur,
            fx_rates=rates,
            fx_updated_at=fx_at,
        )
    except ImportError as exc:
        raise HTTPException(
            status_code=503,
            detail="PDF export needs optional packages: pip install reportlab matplotlib pypdf",
        ) from exc
    fname = export_naming.workspace_filename(
        inst, "Long-Term-Projection", "pdf", start=rows[0].get("month"), end=rows[-1].get("month")
    )
    return download_response(pdf_bytes, "application/pdf", fname)


@router.post("/instances/{instance_id}/results-report")
def results_summary_pdf(
    instance_id: int,
    request: Request,
    job_id: int | None = Form(None),
    display_currency: str | None = Form(None),
    db: Session = Depends(get_db),
):
    """Export only the Results summary (no investment charts)."""
    from app.services import projection_pdf

    user = require_user(request, db)
    inst = require_instance(db, user, instance_id)
    if job_id is not None:
        job = db.query(JobRun).filter(JobRun.id == int(job_id), JobRun.instance_id == inst.id).first()
    else:
        job = db.query(JobRun).filter(JobRun.instance_id == inst.id).order_by(JobRun.started_at.desc()).first()
    if not job or job.status != "done":
        raise HTTPException(status_code=404, detail="No completed result to export.")
    output_view = human_job_view(job, user.enable_iefp_mode)
    details = {
        "cards": output_view.get("cards") or [],
        "sections": output_view.get("sections") or [],
        "bars": output_view.get("bars") or [],
        "recommendation": output_view.get("recommendation") or "",
    }
    cur, rates, fx_at = pdf_currency_context(display_currency, ws_currency(inst))
    try:
        pdf_bytes = projection_pdf.build_results_summary_pdf(
            workspace_name=inst.name,
            result_title=str(output_view.get("title", "Results")),
            result_subtitle=str(output_view.get("subtitle", "")),
            output_details=details,
            display_currency=cur,
            fx_rates=rates,
            fx_updated_at=fx_at,
        )
    except ImportError as exc:
        raise HTTPException(
            status_code=503,
            detail="PDF export needs optional packages: pip install reportlab matplotlib pypdf",
        ) from exc
    metrics = parse_metrics(job.metrics_json)
    period: dict = {"on": job.started_at or datetime.utcnow()}
    if isinstance(metrics, dict) and metrics.get("month"):
        period = {"month": str(metrics["month"])}
    elif isinstance(metrics, list) and metrics and isinstance(metrics[0], dict) and metrics[0].get("month"):
        period = {"start": metrics[0].get("month"), "end": metrics[-1].get("month")}
    fname = export_naming.workspace_filename(inst, "Results-Summary", "pdf", **period)
    return download_response(pdf_bytes, "application/pdf", fname)
