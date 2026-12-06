"""Routes — Analysis page and Market Watch."""

from datetime import datetime

from fastapi import APIRouter, Depends, Request
from fastapi.responses import HTMLResponse, JSONResponse
from sqlalchemy.orm import Session

from app.db import get_db
from app.models import BankStatement
from app.services import (
    analysis_service,
    bank_balance_link,
    market_chart_service,
    market_data_service,
    net_worth_service,
    workspace_service,
)
from app.web.common import (
    ROOT,
    _projection_rows_for_analysis,
    _projection_summary_for_analysis,
    log,
    require_instance,
    require_user,
    templates,
)

router = APIRouter()


@router.get("/api/market")
def api_market(db: Session = Depends(get_db)):
    try:
        market_data_service.refresh_if_stale(db, ROOT)
    except Exception as exc:
        log.warning("market refresh on read failed: %s", exc)
    return JSONResponse(market_data_service.public_dict(db))


@router.get("/api/market/history")
def api_market_history(range: str = "1m", db: Session = Depends(get_db)):
    """Bundled historical series for VWCE/BTC/ETH (EUR). Cached server-side."""
    try:
        r = str(range or "1m").strip().lower()
        bundle = market_chart_service.get_bundle(db, ROOT, r)
        return JSONResponse(bundle)
    except Exception as exc:
        log.warning("market history bundle failed: %s", exc)
        return JSONResponse({"error": "unavailable", "range": str(range or "")}, status_code=503)


@router.get("/instances/{instance_id}/market-watch", response_class=HTMLResponse)
def market_watch_page(instance_id: int, request: Request, db: Session = Depends(get_db)):
    user = require_user(request, db)
    inst = require_instance(db, user, instance_id)
    instances = workspace_service.list_user_workspaces(db, user)
    try:
        market_data_service.refresh_if_stale(db, ROOT)
    except Exception as exc:
        log.warning("market_watch page refresh: %s", exc)
    return templates.TemplateResponse(
        request=request,
        name="market_watch.html",
        context={
            "request": request,
            "user": user,
            "instance": inst,
            "instances": instances,
            "workspace_for_nav": inst,
            "nav_active": "market",
            "show_back_to_dashboard": True,
            "market_payload": market_data_service.public_dict(db),
        },
    )


@router.get("/instances/{instance_id}/analysis-data")
def analysis_data(instance_id: int, request: Request, db: Session = Depends(get_db)):
    user = require_user(request, db)
    inst = require_instance(db, user, instance_id)
    now_m = datetime.utcnow().strftime("%Y-%m")
    stmt_count = db.query(BankStatement).filter(BankStatement.instance_id == inst.id).count()
    latest_stmt = (
        db.query(BankStatement)
        .filter(BankStatement.instance_id == inst.id)
        .order_by(BankStatement.created_at.desc())
        .first()
    )
    latest_m = latest_stmt.statement_month if latest_stmt else None
    bank_balance_link.safe_sync(db, ROOT, inst)
    proj_rows = _projection_rows_for_analysis(db, inst)
    data = analysis_service.build_workspace_analytics(
        inst.finance_db_path,
        inst.logic_db_path,
        include_iefp=bool(user.enable_iefp_mode),
        current_month=now_m,
        statement_count=stmt_count,
        latest_statement_month=latest_m,
        projection_summary=_projection_summary_for_analysis(db, inst),
        projection_rows=proj_rows,
        net_worth=net_worth_service.summary(inst.finance_db_path),
    )
    return JSONResponse(data)


@router.get("/instances/{instance_id}/analysis", response_class=HTMLResponse)
def analysis_page(instance_id: int, request: Request, db: Session = Depends(get_db)):
    user = require_user(request, db)
    inst, member = workspace_service.require_workspace(db, user, instance_id, "read")
    instances = workspace_service.list_user_workspaces(db, user)
    now_m = datetime.utcnow().strftime("%Y-%m")
    stmt_count = db.query(BankStatement).filter(BankStatement.instance_id == inst.id).count()
    latest_stmt = (
        db.query(BankStatement)
        .filter(BankStatement.instance_id == inst.id)
        .order_by(BankStatement.created_at.desc())
        .first()
    )
    latest_m = latest_stmt.statement_month if latest_stmt else None
    bank_balance_link.safe_sync(db, ROOT, inst)
    proj_rows = _projection_rows_for_analysis(db, inst)
    analysis_data_payload = analysis_service.build_workspace_analytics(
        inst.finance_db_path,
        inst.logic_db_path,
        include_iefp=bool(user.enable_iefp_mode),
        current_month=now_m,
        statement_count=stmt_count,
        latest_statement_month=latest_m,
        projection_summary=_projection_summary_for_analysis(db, inst),
        projection_rows=proj_rows,
        net_worth=net_worth_service.summary(inst.finance_db_path),
    )
    return templates.TemplateResponse(
        request=request,
        name="analysis.html",
        context={
            "request": request,
            "user": user,
            "instance": inst,
            "instances": instances,
            "workspace_for_nav": inst,
            "nav_active": "analysis",
            "show_back_to_dashboard": True,
            "analysis_data": analysis_data_payload,
            "balances_summary": net_worth_service.summary(inst.finance_db_path),
            "balances_can_edit": workspace_service.role_allows(member.role, "edit"),
        },
    )
